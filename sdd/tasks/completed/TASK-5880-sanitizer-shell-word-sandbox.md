# TASK-5880: Check glued paths, globs, redirection targets and bare symlinks in the sandbox layer

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.3, Module 3)
**Discovered-from**: `issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531`, `issue:303def078376`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5879
**Assigned-to**: agent:sdd-fix:52487f4f

---

## Context

With a `sandbox_dir` policy, `CommandSanitizer._check_path_sandbox` (Layer 5) checked only whole
`shlex` tokens that looked like paths. Three critical gaps let the shell reach paths outside the
sandbox. All are ALLOWED at MODERATE and PERMISSIVE on `fb7ae348fe`:

- `issue:0cbd4c82688f`: paths glued to a flag (`sort -o/abs`, `grep -f/abs`, `grep -rf/abs`),
  after `=` (`--file=/abs`, `cat x=/abs`), bare `..`, and `$HOME/x` under PERMISSIVE.
- `issue:5ecad43d6fe7`: glob components that dash expands to `..` (`./.[.]/x`, `.?/x`, `.*`), and
  globs that match a symlink leaving the sandbox.
- `issue:7f05aaf6b531`: redirection targets glued to the operator (`>/abs`, `x>/abs`,
  `>~/.profile`, `</abs`). `shlex` does not split on `<` / `>`.
- `issue:303def078376` (folded in after the review): a bare name that is a symlink in the working
  directory (`cat link`, `sort -olink x`, `cp -t linkdir x`, `cd linkdir`) is never resolved.

The review of the first implementation (codex and a Claude subagent) also found that glob expansion
was unbounded (`*/*/…` over looping symlinks took 1.5 s at 10 levels, growing exponentially, and a
1,000-level pattern raised `RecursionError`), and that a here-document body was scanned as arguments
(`cat <<'EOF'` with `$HOME` in the body was denied).

## Scope

- Add a `/bin/sh` word scanner (`_shell_words`) for Layer 5. It removes quotes and escapes, splits
  on unquoted `| & ; < > ( )`, marks redirection targets, and records per character whether the
  shell sees it unquoted and whether the word holds a `$`/backtick expansion.
- Rewrite `_check_path_sandbox(words, base=None)` to check each word's candidates: the word itself
  when it names a path, values glued after a run of option letters, and values after `=`. Keep the
  rev 0.1 `~` readings and the rev 0.2 `base` (relative join) with containment against the sandbox
  root.
- Deny `$`/backtick expansions, brace expansion, bracket globs and dot-leading glob components.
  Expand other globs and check each match. Allow `/dev/null`.
- Expand globs one component at a time without recursion (`_expand_glob`), under a budget of
  `_GLOB_SCAN_LIMIT` directory entries shared by all globs of one command; past it the command gets
  a reason (risk 0.5, NEEDS_REVIEW).
- A bare name at offset 0, after a run of option letters or after `=`, that is a symlink in `base`,
  is a path candidate (`_is_link_name`).
- A `<<` delimiter and its here-document body are not words. A quoted body is skipped; an unquoted
  body yields an expanding word only when it holds `$(` or a backtick (`_heredoc_bodies`).
- `validate()` passes `_sandbox_argument_words(raw)`; `validate_path()` passes
  `[_ShellWord.literal_path(path)]`.
- Regression tests at MODERATE and PERMISSIVE in `test_command_sanitizer_core.py`.

**NOT in scope**: ordering inside command lists (`issue:679a24dbdb4f`), env assignments in the
command string (`issue:cb66794dbfa5`), launchers and interpreters (`issue:d0afd898c480`), paths in
`sed`/`awk` program text (`issue:41eebc05bb80`), directory changes inside the command (`cd x && …`,
`env -C`, `git -C`: `issue:289c322ea84c`), and any change to Layers 0-4 or 6, `SecurityPolicy`, or
ShellTool.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `_ShellWord`, `_shell_words`, candidate helpers, `_check_path_sandbox(words, base)` and its helpers |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY | rev 0.3 regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# command_sanitizer.py (fb7ae348fe) imports: logging (:27), os (:28), re (:29), shlex (:30),
#   dataclass/field (:31), Enum (:32), Path (:33), Dict/List/Optional/Set/Tuple (:34)
# test_command_sanitizer_core.py imports pytest and, from parrot.security.command_sanitizer:
#   CommandSanitizer, CommandVerdict, SecurityLevel, SecurityPolicy, ValidationResult
```

### Existing Signatures to Use

```python
class CommandSanitizer:
    def validate(self, command: str, cwd: Optional[str] = None) -> ValidationResult:  # :739; Layer 5 call :843
    def _sandbox_cwd(self, cwd: Optional[str]) -> Tuple[Optional[Path], List[str]]:   # TASK-5879
    def _check_path_sandbox(self, tokens: List[str], base: Optional[Path] = None) -> Tuple[List[str], float]:  # :1080
    def validate_path(self, path: str) -> ValidationResult:  # sandbox call :1202
```

### Does NOT Exist

- No `glob` import, no `_ShellWord`, no `_shell_words`, no `_sandbox_argument_words`.
- No exemption for `/dev/null` in the sandbox check.
- No other caller of `_check_path_sandbox` outside `command_sanitizer.py` (checked with grep over
  `packages/`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer.validate",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_path_sandbox",
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer.validate_path"
  ]
}
```

---

## Implementation Notes

- Dash semantics: a glob component matches dot names (including `.` and `..`) only when the
  component starts with `.`; bracket expressions differ between shells and Python `glob`, so they
  are denied rather than emulated.
- A `$` starts an expansion only before a name, digit, special parameter, `{` or `(` (and, unquoted,
  `'` / `"` for bash `$'…'`); `grep 'end$'`, `grep "end$"` and `awk '{print $1}'` stay allowed.
- Glued values are checked as written: the shell globs whole words only, and `~` after `=` is checked
  in both readings, as rev 0.1 does for whole words.
- A value made only of `/` is a separator (`cut -d/`, `sort -t/`), not a path.
- Over-denials accepted as fail-closed under a `sandbox_dir` (not with it unset): any unquoted
  `$NAME` (`echo $HOME`), bracket globs (`ls [a-z]*`) and brace expansion (`echo {a,b}`). The
  shell would rewrite each into words this layer cannot see.
- A bare name that does not exist is not a path, so `echo hello` and `grep token x` are unaffected;
  only a symlink can take a bare name under a directory inside the sandbox out of it.
- Run pytest with `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-tools/src`.
- `black` line length 120 on `command_sanitizer.py` (black-clean before this task). The test file
  was not black-clean before; only the appended block is formatted.

---

## Implementation Blueprint

### Steps (in order)

1. Module helpers above the `CommandSanitizer` section: `_ShellWord`, `_shell_words`,
   `_sandbox_argument_words`, `_looks_like_path`, `_is_glued_path`, `_path_candidates`,
   `_has_brace_expansion`, `_glob_problem`, `_glob_pattern`. *Why*: Layer 5 must see the words the
   shell sees, not `shlex` tokens.
2. `_check_path_sandbox(words, base=None)` loops over words and calls `_word_sandbox_problem`, then
   `_candidate_sandbox_problem`, then `_glob_outside_sandbox` and `_path_outside_sandbox`. Keep
   `base = base or self._sandbox_resolved` and containment against `self._sandbox_resolved`.
3. Call sites: Layer 5 in `validate()` and `validate_path()`.
4. Tests: four classes (glued paths, expansions, globs, redirections) plus a no-sandbox control.
5. Review follow-ups: `_ScanBudget` + `_expand_glob` replace `glob.iglob`; `_heredoc_bodies`;
   `_is_link_name` in `_path_candidates(word, base)`; three more test classes (bare symlinks, glob
   budget, here-documents).

```python
# validate(), Layer 5
path_reasons, path_risk = self._check_path_sandbox(_sandbox_argument_words(raw), base=base)
# validate_path()
sandbox_reasons, sandbox_risk = self._check_path_sandbox([_ShellWord.literal_path(path)])
```

### FILL IN checklist

- [x] helpers + `_check_path_sandbox` rewrite with Google docstrings
- [x] both call sites
- [x] every row of the spec §4 rev 0.3 table, both levels
- [x] `ruff check` clean; `black --check` clean on `command_sanitizer.py`

---

## Acceptance Criteria

- [x] Every repro of the four issues is DENIED at MODERATE and PERMISSIVE with `sandbox_dir`.
- [x] `*/` × 12 over three looping symlinks returns within seconds with a not-allowed verdict;
  `*/` × 1000 returns a verdict (no `RecursionError`).
- [x] A quoted here-document body is not checked; an unquoted one that runs `$(…)` is DENIED.
- [x] `2>/dev/null`, `2>&1`, quoted patterns, `cut -d/` and in-sandbox globs stay ALLOWED.
- [x] `ls ..` from a `cwd` one level inside the sandbox stays ALLOWED (rev 0.2 `base`).
- [x] Without `sandbox_dir` nothing changes.
- [x] All Validation Commands pass; `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py -q`

---

## Test Specification

See spec §4, rev 0.3 table. Each deny case must fail on `fb7ae348fe` (checked: 66 of the new
cases fail there). The 2 allowed cases that also fail there are `ls x 2> /dev/null` at both levels,
which the old check denied. The review classes (`TestSandboxBareSymlinks`, `TestSandboxGlobBudget`,
`TestSandboxHereDocuments`) were also run against the pre-review sanitizer: 30+ of their cases
fail there, among them every bare-symlink deny case at both levels, both glob-budget cases and every
here-document body case.

---

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (session actor `agent:sdd-fix:52487f4f`) in a
baseline tree on the FEAT-939 tip, then fast-forwarded onto
`feat-FEAT-939-security-command-sanitizer-fixes`.

---

## Completion Note

**Completed by**: agent:sdd-fix:52487f4f (Claude Opus 5.5), 2026-12-02. Verification: verified.

**Resolves**: `issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531`, `issue:303def078376`
(claimed by this session before the work; `303def078376` claimed after the review, before folding it in).

**What changed**: `command_sanitizer.py` Layer 5 reads `/bin/sh` words (`_shell_words`), checks
redirection targets, values glued to a flag or after `=`, bare `..`, glob matches and bare-name
symlinks in the working directory, and denies `$`/backtick expansions, brace expansion, bracket globs
and dot-leading glob components. Globs expand without recursion under a 10,000-entry budget per
command (`_expand_glob`, `_ScanBudget`); here-document delimiters and bodies are not words
(`_heredoc_bodies`). 165 new collected test cases: 116 in the first five classes (glued paths, expansions, globs, redirections, no-sandbox control) and 49 in the three review classes (bare symlinks 28, glob budget 4, here-documents 17).

**Validation** (rebased on `ea489815c0`, `PYTHONPATH` = tree sources, import path checked):
the four Validation Commands 335 passed; the feature's 7-file test contract 472 passed; the wider
sanitizer / shell_tool / security set 664 passed; `ruff check` clean on both files; `black --check`
clean on `command_sanitizer.py`. The new review classes fail on the pre-review sanitizer (30+ cases).
13 failures in `test_pythonrepl_security.py` / `test_security_base_executor.py` are identical with and
without this change (pre-existing, outside the contract).

**Review triage** (codex `exec` read-only review; Claude `code-review` subagent, same neutral brief):
- codex P1, glob traversal unbounded (1.48 s at 10 levels, reproduced): CONFIRM, fixed (0.09 s, NEEDS_REVIEW).
- codex P2, `RecursionError` on `*/` × 1000 (reproduced): CONFIRM, fixed (iterative walker).
- codex P2, quoted here-document body denied (reproduced): CONFIRM, fixed.
- subagent, bare-name symlink (`cat lp`, `sort -olp`, `cp -t lnk`, reproduced): CONFIRM, fixed by
  folding in `issue:303def078376`.
- subagent, `cd lnk` allowed at PERMISSIVE: CONFIRM, fixed by the same rule. The wider in-command
  directory change class (`cd; cat .ssh/x`, `cd sub && cat link`, `env -C`, `git -C`) is
  pre-existing and needs a policy decision: REJECT for this task, filed as `issue:289c322ea84c`.
- subagent, `sed 'w /abs'` in program text: pre-existing interpreter class (also `sed e`, `sed r`,
  `awk print >`): REJECT for this task, filed as `issue:41eebc05bb80` (related `issue:d0afd898c480`).
- subagent, over-denial of unquoted `$NAME`, bracket globs and brace expansion: REJECT as a defect;
  intended fail-closed behaviour under a `sandbox_dir`, now documented in spec rev 0.3 Non-Goals.
- subagent, docstring said "every path a command can touch": CONFIRM, fixed (the docstring now
  lists what the check does not see).
The subagent's first hand-back was the single word "placeholder"; it was asked again and its second
report was spot-checked by running `validate()` before any finding was adopted.

**Not done here**: `issue:cb66794dbfa5` (env assignments in the command string; seen during review as
`HOME=/etc cat x` allowed at PERMISSIVE) stays open and unclaimed, as do `issue:679a24dbdb4f` and
`issue:d0afd898c480`.

**Follow-up after close** (commit `3910aae906`, same session): checking the here-document skip in
`8e02e417db` against how `/bin/sh` and bash read the same text found lines the shell runs but Layer 5
skipped (verified with `validate()`, all ALLOWED at PERMISSIVE on `8e02e417db`): a `<<` inside a
comment, a `<<` in bash `(( ))` arithmetic, a CRLF delimiter line, a bash `$'…'` delimiter, and a
backslash-joined terminator in an unquoted body. Fixed fail-closed: a body is skipped only for a
quoted, plain delimiter with no `((` in the command and no comment on the `<<` line; every other body
is checked like ordinary words; `$[` counts as an expansion; `\r` is not a blank. Also
`issue:9a24af5f15a8` (claimed by this session, reported again by host session `ai-parrot-98`): a NUL
byte in a `~user` word is refused instead of raising `ValueError`. 14 more test cases (12 fail on
`8e02e417db`); core file 193 passed, feature contract 486 passed, wider set 678 passed.

**Follow-up after close (2)** (commit `b8d2c42274`, host session `ai-parrot-98`, asked by the user):
an independent Claude review of `ea489815c0..fc467f0abf` (codex was blocked by its provider's content
filter) found that a quote inside a `#` comment opened a quoted string in `_shell_words` that ran
across the newline and hid the next line from Layer 5. `cat f # it's\ncat /opt/y #'` and
`cat f # say "hi\ncat /opt/y #"` were ALLOWED at MODERATE and PERMISSIVE on `fc467f0abf` (and on
`ea489815c0` and `dev`: pre-existing, not a TASK-5880 regression); a backslash ending a comment
(`cat f # x\` then `/opt/y`) was ALLOWED too. Dropping comments alone would be unsafe, because the
parser does not follow `${…}` or `((…))`, where the shell reads `#` literally. So `_shell_words`
gains `skip_comments`, and `_sandbox_argument_words` checks the words of both readings (comments kept
and comments dropped, deduplicated); a command without `#` is read once, as before. A comment starts
only after a blank, `; & | (` or the start (not after `)`, `<`, `>`: `<(true)#x` is one word).
`TestSandboxComments`: 16 cases, 10 fail on `fc467f0abf` (the other 6 guard the literal-`#` and
plain-comment controls). On top of the TASK-5879 review fixes (`c5f3a05ec4`, `286d5d560f`): core
file 209 passed, feature contract 522 passed; ruff clean on the feature's changed files. A path
written inside a comment is still checked (unchanged, fails closed).

**Follow-up after close (3)** (commits `80b85eb3f8` and `a649107316`, host session `ai-parrot-0f`,
the second case reported by `ai-parrot-98`; each shape checked against real `sh`/`bash` reading the
outside file):
- After a subshell's `)` the shell starts a comment too, but the reading that drops comments did not:
  `(cat f)#it's` + newline + `cat /opt/y #'` was ALLOWED at PERMISSIVE on `0f12572cb1`. That reading
  now drops a comment at every word-initial `#`; the reading that keeps comments still covers bash's
  literal `<(true)#x`. 3 cases in `TestSandboxComments`, 2 fail on `0f12572cb1` (the third, with a
  blank before `#`, already passed).
- `_shell_words` treated a backslash-newline as a quoted character that opens a word, but the shell
  removes it before splitting words. So `cat f \<newline>#it's` + newline + `cat /opt/y #'` kept the
  `#` mid-word in both readings (ALLOWED at MODERATE and PERMISSIVE); found while fixing it, and
  also ALLOWED: `cat <<\<newline>-'E'` (the `-` was lost, so the command after a `\tE` terminator was
  skipped as body), `(\<newline>(x<<"E"))` at PERMISSIVE (arithmetic not seen, so a "body" the shell
  runs was skipped) and `cat $\<newline>HOME/x` (expansion not seen). Line continuations are now
  removed in the word loop, inside operator runs and after `$`. `cat f\<newline>#it's` (no blank) is
  correctly one word: the shell reads a single file `f#its…`. `TestSandboxLineContinuation`: 12
  cases, 10 fail on `80b85eb3f8` (the 2 that pass are ALLOWED controls).
- Core file 224 passed, feature contract 537 passed, wider sanitizer/shell-tool set 729 passed;
  black and ruff clean on the changed files.
