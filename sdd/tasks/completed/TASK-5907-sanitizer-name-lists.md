# TASK-5907: Refuse the options that read file names from a file or stdin under a sandbox_dir

**Feature**: FEAT-939 — Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`
**Spec**: `sdd/specs/security-command-sanitizer-fixes.spec.md` (rev 0.6, Module 14)
**Discovered-from**: `issue:5182993c8f59`
**Status**: done
**Priority**: critical
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5906
**Assigned-to**: agent:sdd-fix:34823831

---

## Context

Layer 5 checks the words of the command line. A program that takes file NAMES from a file or stdin
opens paths that never appear as a word, and `printf` octal escapes write such a path without a `/`
in the line. On `308da65722`, with `moderate(sandbox_dir=<tmp>)`, each of these printed
`/etc/hostname`: `printf '\057etc\057hostname\0' | sort --files0-from=-`,
`printf '\057etc\057hostname\n' | tar -cf out.tar -T -` then `tar -xOf out.tar`, and
`printf '\057etc\057hostname\n' | zip -q out.zip -@` then `unzip -p out.zip`.

## Scope

`_name_list_problem(name, args) -> Optional[str]`, called under a `sandbox_dir` from
`_check_simple_command` (so launched commands count), risk 0.8:

- `sort`/`gsort`, `wc`, `du`: `--files0-from` (and its getopt abbreviations).
- `tar`/`gtar`/`bsdtar`: `-T` in a short cluster or glued, `--files-from` (abbreviations, but not
  `--file`), an old-style first argument holding `T`; also `-P`/`--absolute-names` (extraction writes
  the archive's absolute names).
- `zip`: a short word holding `@` (`-@`, `-i@list`, `-x@list`), `--names-stdin`.
- `file`: `-f` in a short cluster, `--files-from`.
- `md5sum`, `sha1sum`, `sha224sum`, `sha256sum`, `sha384sum`, `sha512sum`, `b2sum`, `cksum`, `shasum`:
  `-c` in a short cluster, `--check` (abbreviations).
- `find`: a `-files0-from` argument.
- `rsync`: `--files-from`.
- `git`: `--pathspec-from-file` (abbreviations from `--pathspec-f`), `--stdin-paths`.
- `cpio`: refused outright (names come from stdin or the archive).
- Added during implementation, same class: `pax` refused outright; `7z`/`7za`/`7zr` refused outright
  (`@listfile`, and `7z a o.7z '-i!/etc/hostname'` archived the outside file while `validate()` allowed it);
  a tar `@archive` word (bsdtar reads it).

Abbreviations: a long option `--x…` (before any `=`) of at least three characters that is a prefix of
a refused name counts, unless it is itself a real option of that program listed as an exception.

**NOT in scope**: pattern lists (`--exclude-from`, `-X`, `grep -f`), whose file is a word Layer 5 checks.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# nothing new
```

### Existing Signatures to Use

```python
# command_sanitizer.py @ 308da65722
def _chdir_option_problem(name: str, args: List[str]) -> Optional[str]:   # :924 — same shape
    def _check_simple_command(self, words, depth=0, base=None, total=1) -> Tuple[List[str], float]:   # :2451
```

### Does NOT Exist

- `_name_list_problem`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/command_sanitizer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_command_sanitizer_core.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/command_sanitizer.py#CommandSanitizer._check_simple_command"
  ]
}
```

## Implementation Notes

- A list file inside the sandbox is refused too: its content is read when the command runs, after
  validation, and stdin (`-`) cannot be read at all.

## Implementation Blueprint

1. `_name_list_problem` with a per-program table; wire it next to `_chdir_option_problem`.
2. `TestSandboxNameLists`: the issue's repros and the table DENIED at MODERATE and PERMISSIVE with a
   sandbox; `sort f`, `tar -cf out.tar f`, `tar --file=a.tar -x`, `zip -q out.zip f`, `sha256sum f`,
   `wc -l f`, `find . -name x` ALLOWED; without a sandbox nothing changes.

## Acceptance Criteria

- [ ] The issue's three repros are DENIED at MODERATE and PERMISSIVE with a `sandbox_dir`; each was
      ALLOWED on `308da65722`.
- [ ] All Validation Commands pass; `ruff check` clean on the changed files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_command_sanitizer_core.py -q`
- `pytest packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py -q`

## Test Specification

`TestSandboxNameLists` (core): see spec §4 "Rev 0.6 tests".

## Agent Instructions

Implemented directly in the `/sdd-fix` SDD lane (actor `agent:sdd-fix:34823831`).

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix session, actor agent:sdd-fix)
**Date**: 2026-12-02
**Implementing commit**: 38b1f98536c7b8aa2c247eacd8ff5bed11bddd96
**Resolves**: issue:5182993c8f59

- `_NameLists` (one frozen dataclass per program) and `_name_list_problem(name, args)`, called
  next to `_chdir_option_problem` under a `sandbox_dir`, so launched commands count too
  (`timeout 5 sort --files0-from=-`, `env tar -T`). Every check stops at `--`.
- The issue's three repros are DENIED at MODERATE and PERMISSIVE with a `sandbox_dir`; without a
  sandbox nothing changes.
- Abbreviations: each refused long option carries its shortest counting prefix: 3 characters by
  default, `--pathspec-f` for git (so `--pathspec-file-nul` stays allowed), `--stdin-` for
  `--stdin-paths` (so `--stdin` stays allowed). `tar --file` is the listed exception; `tar --fil` is
  refused (GNU tar rejects it as ambiguous anyway).
- Short letters are refused anywhere in a short word, as `_chdir_option_problem` does, so a glued
  value holding the letter is over-denied (`tar -cfT.tar`), fail-closed.
- Scope additions, same class, also recorded in the spec (§2 item 5) and the Scope above: `pax`
  and `7z`/`7za`/`7zr` are refused outright (7z `@listfile`; and `7z a o.7z '-i!/etc/hostname'` was
  verified to archive the outside file while `validate()` allowed it at PERMISSIVE); a tar `@archive`
  word is refused (bsdtar reads it). The 7z `--` handling was verified: after `--`, `@list` is a file name.
- Validation: 959 tests pass across the three sanitizer test files; ruff and black clean.
