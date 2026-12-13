---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [sdd-done, ledger, closeout, cli, error-handling]
feature_id: FEAT-990
status: approved
created: 2026-12-08
source: ledger (issue:71f14d067d8b) via /sdd-fix
---

# Feature Specification: close_resolved_issues refuses an unreadable --index cleanly

**Feature ID**: FEAT-990
**Date**: 2026-12-08
**Author**: /sdd-fix (Claude)
**Status**: approved
**Target version**: next patch release

---

## 1. Motivation & Business Requirements

### Problem Statement

`parrot.sdd.scripts.close_resolved_issues` is the `/sdd-done` close step
(`parrot sdd closeout resolve-issues`). It reads the per-spec or brief index with no error handling:
`close_resolved_issues()` runs `json.loads(index_file.read_text(encoding="utf-8"))` (line 182) and
`main()` catches nothing. A wrong `--index` path or a truncated index therefore ends in a raw Python
traceback with exit 1, not a clear refusal.

Repro (read-only: the index is read before any ledger call):

```
python -m parrot.sdd.scripts.close_resolved_issues --worktree <any git dir> \
    --index sdd/briefs/missing.index.json --base HEAD --actor agent:sdd-brief --dry-run
# -> FileNotFoundError traceback, exit 1
# Same with an index file containing `{"tasks": [` -> json.JSONDecodeError traceback, exit 1
```

`/sdd-done` runs this helper for the feature and brief lanes (`.claude/commands/sdd-done.md`, the
`--index sdd/briefs/<slug>.index.json ... --dry-run` step) and treats a failure as report-and-continue,
so the user sees a traceback where a one-line reason belongs. The 2.3.0 release smoke
(`test_wheel_only_foreign_repo.py`, run 47956692443) hit it first; its fixture now seeds the brief index
(PR #2310), so nothing covers the missing-file path any more.

### Goals
- A missing, unreadable or unparsable index makes `main()` print exactly one line,
  `close_resolved_issues: cannot read index <path>: <reason>`, to stderr, print nothing to stdout and
  return 2 — a controlled refusal, the same exit code argparse already uses for a bad invocation.
- An index whose top-level JSON value is not an object is refused the same way (it would otherwise
  traceback with `AttributeError` on `index.get`).
- Library callers of `close_resolved_issues()` get one typed exception, `IndexReadError`, instead of
  whichever of `FileNotFoundError` / `IsADirectoryError` / `PermissionError` / `JSONDecodeError` /
  `UnicodeDecodeError` / `AttributeError` happened to fire.
- Unit tests cover the missing-file, malformed-JSON and non-object cases.

### Non-Goals (explicitly out of scope)
- `issue:70eaa18f007b` (the feature lane closing ledger issues before the push) — same file, separate
  ledger issue, not claimed by this run.
- Validating the index *schema* (missing `tasks`, wrong field types). An object without `tasks` keeps
  its current behaviour: no links, empty report, exit 0.
- Error handling for the `git diff` subprocess or the ledger calls; they already have their own paths.
- Any change to `.claude/commands/sdd-done.md` or the `parrot sdd` CLI mount in `parrot/sdd/cli.py`
  (it returns `main()`'s exit code unchanged).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3ae6a9261c5fd02cfcef96dcf2c8215614c1dce8b7d267b39aeace48b80640e9 evaluation_digest=sha256:a9f3ec35225cb42ee1562a9e09a28202ba7982245369ca203b8d7063d88f6714 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Move the index read out of `close_resolved_issues()` into a private helper, `_load_index(index_file)`,
that converts every read/parse failure into `IndexReadError(index_file, reason)`. `main()` catches
`IndexReadError` only — never a bare `OSError`/`ValueError`, which would mislabel unrelated failures
(pydantic's `ValidationError` is a `ValueError`) as index problems — writes the one-line refusal to
stderr and returns 2.

### Integration Points
| Existing Component | Integration Type | Notes |
|---|---|---|
| `close_resolved_issues()` | modifies | calls `_load_index()` instead of the inline `json.loads(...)` |
| `main()` | modifies | `try`/`except IndexReadError` around the `close_resolved_issues(...)` call |
| `parrot sdd closeout resolve-issues` (`parrot/sdd/cli.py:331`) | unchanged | propagates `main()`'s return value |

### New Public Interfaces

```python
class IndexReadError(ValueError):
    """The ``--index`` file is missing, unreadable, not JSON, or not a JSON object."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"cannot read index {path}: {reason}")
```

`ValueError` as the base keeps any caller that already catches `ValueError` working.

---

## 3. Module Breakdown

### Module 1: refuse an unreadable index
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**:
  - Add `IndexReadError` (above) next to the other module-level classes.
  - Add `_load_index(index_file: Path) -> dict`:
    - `index_file.read_text(encoding="utf-8")`; on `OSError` raise `IndexReadError(index_file,
      exc.strerror or str(exc))`; on `UnicodeDecodeError` raise `IndexReadError(index_file, str(exc))`.
    - `json.loads(...)`; on `json.JSONDecodeError` raise `IndexReadError(index_file, str(exc))`.
    - When the result is not a `dict`, raise `IndexReadError(index_file,
      f"expected a JSON object, got {type(data).__name__}")`.
    - Chain with `from exc` so the original error stays on `__cause__`.
  - In `close_resolved_issues()`, replace the inline `json.loads(index_file.read_text(...))` with
    `_load_index(index_file)`; document `Raises: IndexReadError` in its docstring.
  - In `main()`, wrap the `close_resolved_issues(...)` call: on `IndexReadError` write
    `f"close_resolved_issues: {exc}"` (one line, trailing newline) to `sys.stderr` and return 2; print no
    JSON report. Add `import sys`.
  - Update the module docstring's exit-code sentence: exit 0 normally, 2 when invoked wrongly or when the
    index cannot be read.
- **Depends on**: nothing.

### Module 2: tests
- **Path**: `tests/sdd_scripts/test_close_resolved_issues.py` (the helper's existing test file)
- **Responsibility**: the four tests in §4; extend the existing
  `from scripts.sdd.close_resolved_issues import ...` line with `IndexReadError` and `main`.
- **Depends on**: Module 1.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_main_refuses_missing_index` | 1 | `main([...])` with a `--index` that does not exist returns 2; stderr is one line starting `close_resolved_issues: cannot read index ` and containing the path; stdout is empty |
| `test_main_refuses_malformed_index` | 1 | index file containing `{"tasks": [` → returns 2, same stderr shape, stdout empty |
| `test_main_refuses_non_object_index` | 1 | index file containing `[]` → returns 2; stderr names `expected a JSON object, got list` |
| `test_close_resolved_issues_raises_index_read_error` | 1 | library call with a missing index raises `IndexReadError` (an instance of `ValueError`) whose `path` is the joined worktree path and whose `__cause__` is the `FileNotFoundError` |

All four use `tmp_path` as the worktree and pass `--dry-run`; none reaches the ledger, because the index
is read first.

### Validation Contract

tests:
- tests/sdd_scripts/test_close_resolved_issues.py
- packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py
markers: none

### Validation Notes

Run from the feature worktree root with `PYTHONPATH=packages/ai-parrot/src:.` (the shared venv is
editable-installed against the main checkout; `.` makes the `scripts.sdd` shim importable).

---

## 5. Acceptance Criteria

- [ ] The repro in §1 (missing index, and an index containing `{"tasks": [`) exits 2 with exactly one
      stderr line `close_resolved_issues: cannot read index <path>: <reason>` and no traceback; stdout is
      empty.
- [ ] An index whose top-level value is not a JSON object is refused the same way.
- [ ] A valid index behaves exactly as before: all existing tests in
      `tests/sdd_scripts/test_close_resolved_issues.py` pass unchanged.
- [ ] The four new tests in §4 pass; `packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py`
      still passes.
- [ ] `ruff check` is clean on both changed files.
- [ ] No public symbol, file or dependency beyond §2 New Public Interfaces and §6 Edit Sites.

---

## 6. Codebase Contract

### Verified Imports
```python
from scripts.sdd.close_resolved_issues import _task_file, close_resolved_issues, collect_links
# verified: tests/sdd_scripts/test_close_resolved_issues.py:11 (shim: scripts/sdd/close_resolved_issues.py
# aliases sys.modules to parrot.sdd.scripts.close_resolved_issues)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
class CloseReport(BaseModel):  # line 76
def _parse_json(stdout: str) -> dict:  # line 143
def close_resolved_issues(  # line 155 — keyword-only: worktree, index_path, base, feature_id=None,
    *, worktree: Path, index_path: Path, base: str, ...  # actor="agent:sdd-done", dry_run=False,
) -> CloseReport:  # changed_files=None, ledger=_default_runner
    index_file = index_path if index_path.is_absolute() else worktree / index_path  # line 181
    index = json.loads(index_file.read_text(encoding="utf-8"))  # line 182
def main(argv: list[str] | None = None) -> int:  # line 254 — argparse; prints report JSON; returns 0
```

### Does NOT Exist (Anti-Hallucination)
- ~~`IndexReadError`~~, ~~`_load_index`~~ — created by this feature.
- ~~`import sys`~~ in `close_resolved_issues.py` — not imported today; Module 1 adds it.
- ~~a dedicated test file under `packages/ai-parrot/tests/` for this helper~~ — its behaviour tests live
  in the repo-root `tests/sdd_scripts/test_close_resolved_issues.py`; the package-level
  `test_scripts_closeout_helpers.py` only checks import, `--help` and the shim.

### Edit Sites (Blueprint Anchors)

Verified against: `dfc2f27176` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `    index = json.loads(index_file.read_text(encoding="utf-8"))` | `close_resolved_issues.py:182` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `    report = close_resolved_issues(` | `close_resolved_issues.py:264` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `class CloseReport(BaseModel):` | `close_resolved_issues.py:76` | 1 |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | `from scripts.sdd.close_resolved_issues import _task_file, close_resolved_issues, collect_links` | `test_close_resolved_issues.py:11` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The module already treats stdout as its output contract (`print(report.model_dump_json(...))  # noqa:
  T201`). The refusal goes to `sys.stderr` with `sys.stderr.write(...)`, so stdout stays empty for
  callers that parse it.
- Google-style docstrings and full type hints on the new class and helper.

### Known Risks / Gotchas
- Catching `ValueError` in `main()` would also swallow pydantic `ValidationError`s raised while building
  the report; catch `IndexReadError` only.
- `UnicodeDecodeError` is a `ValueError`, not an `OSError`; handle it explicitly in `_load_index()`.

---

## Consequences

<!-- decision-audit: input_digest=sha256:3ae6a9261c5fd02cfcef96dcf2c8215614c1dce8b7d267b39aeace48b80640e9 evaluation_digest=sha256:a9f3ec35225cb42ee1562a9e09a28202ba7982245369ca203b8d7063d88f6714 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/615876075757/scratchpad/dev-clone/sdd/specs/scripts-close-resolved-issues-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: cli, closeout, error-handling, ledger, sdd-done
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
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cli",
      "closeout",
      "error-handling",
      "ledger",
      "sdd-done"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/615876075757/scratchpad/dev-clone/sdd/specs/scripts-close-resolved-issues-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a9f3ec35225cb42ee1562a9e09a28202ba7982245369ca203b8d7063d88f6714",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:3ae6a9261c5fd02cfcef96dcf2c8215614c1dce8b7d267b39aeace48b80640e9",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 10. Documentation

- **Policy**: `none` (internal helper; behaviour documented in the module docstring)

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | /sdd-fix | Initial spec from `issue:71f14d067d8b` |
