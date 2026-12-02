# TASK-5880: Check glued paths, globs and redirection targets in the sandbox layer

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.3, Module 3)
**Discovered-from**: `issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531`
**Status**: pending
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
- `validate()` passes `_sandbox_argument_words(raw)`; `validate_path()` passes
  `[_ShellWord.literal_path(path)]`.
- Regression tests at MODERATE and PERMISSIVE in `test_command_sanitizer_core.py`.

**NOT in scope**: ordering inside command lists (`issue:679a24dbdb4f`), bare-name symlinks
(`issue:303def078376`), env assignments in the command string (`issue:cb66794dbfa5`), and any change
to Layers 0-4 or 6, `SecurityPolicy`, or ShellTool.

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

- [ ] Every repro of the three issues is DENIED at MODERATE and PERMISSIVE with `sandbox_dir`.
- [ ] `2>/dev/null`, `2>&1`, quoted patterns, `cut -d/` and in-sandbox globs stay ALLOWED.
- [ ] `ls ..` from a `cwd` one level inside the sandbox stays ALLOWED (rev 0.2 `base`).
- [ ] Without `sandbox_dir` nothing changes.
- [ ] All Validation Commands pass; `ruff check` clean on both files.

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
which the old check denied.

---

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (session actor `agent:sdd-fix:52487f4f`) in a
baseline tree on the FEAT-939 tip, then fast-forwarded onto
`feat-FEAT-939-security-command-sanitizer-fixes`.

---

## Completion Note

*(Agent fills this in when done)*
