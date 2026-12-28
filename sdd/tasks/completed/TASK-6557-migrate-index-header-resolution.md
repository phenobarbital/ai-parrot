# TASK-6557: migrate-index resolves headers from sdd/config.json and the spec frontmatter

**Feature**: FEAT-1041 — migrate-index honours sdd/config.json and the spec frontmatter
**Spec**: `sdd/specs/scripts-migrate-index-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:71ea47b2f634` (ledger, severity major) — "parrot sdd docs migrate-index hardcodes base_branch 'dev' and leaves spec null"

---

## Context

`parrot sdd docs migrate-index` writes `"base_branch": "dev"` into every per-spec index header
and `_orphans.json`. It leaves `"spec": null` whenever the monolith does not carry the spec
path, even when `sdd/specs/<slug>.spec.md` or `sdd/specs/<KEY>-<slug>.spec.md` exists. In a
repository whose base is `master`, every migrated feature then branches from and targets
`dev`. This task implements spec §2 Overview, steps 1–3, plus the `--dry-run` plan and the
`--root` flag (spec Module 1).

---

## Scope

**Ladder**: R7 · reuses `read_declared_base_branch` (sdd_meta.py:149), `find_repo_root` (config.py:179), `load_sdd_config` (config.py:356), `default_sdd_config` (config.py:174), `re` · est. 45 LOC

- Add a keyword-only `root: Path | None = None` to `migrate()`. Resolve it as spec §2 step 1
  describes, and load the configuration once, before any write.
- Add the private helpers `_resolve_spec()` and `_resolve_base_branch()` with exactly the
  signatures and contracts of the spec's Interface Skeleton.
- Use them for every per-feature header. `_orphans.json` takes `config.base_branch`.
- With `--dry-run`, print one `PLAN` line per planned file on stdout, orphans included.
- Add `--root` to `main()`. Turn `SddConfigError` into `ERROR: <message>` on stderr and exit
  code 2.
- Extend `tests/sdd_scripts/test_migrate_index.py` with the 14 unit tests of spec §4. The 7
  existing tests stay unchanged.

**NOT in scope**: the index `type` (stays `"feature"`); rewriting indexes that already exist;
any change to `parrot.sdd.config` or `parrot.knowledge.wiki.ledger.sdd_meta`; matching specs
by a bare `*-<slug>` suffix; the wiki page (TASK-6558).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | Root/config resolution, the two helpers, the header fields, the dry-run plan and `--root` |
| `tests/sdd_scripts/test_migrate_index.py` | MODIFY | `repo` fixture and the 14 new unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import re  # stdlib
from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:149
from parrot.sdd.config import (  # verified: packages/ai-parrot/src/parrot/sdd/config.py:22, :97, :174, :179, :356
    SddConfig,
    SddConfigError,
    default_sdd_config,
    find_repo_root,
    load_sdd_config,
)
from scripts.sdd.migrate_index import migrate  # tests — verified: tests/sdd_scripts/test_migrate_index.py:10
from scripts.sdd.migrate_index import main     # tests — same shim; scripts/sdd/migrate_index.py aliases parrot.sdd.scripts.migrate_index
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py
def _build_meta_registry(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:  # line 42
def migrate(source: Path, dest: Path, dry_run: bool = False) -> int:  # line 73 — header dicts at :109-118 and :131-140
def main(argv: list[str] | None = None) -> int:  # line 150 — `args = parser.parse_args(argv)` :172, `return migrate(...)` :173

# packages/ai-parrot/src/parrot/sdd/config.py
class SddConfigError(ValueError):  # line 22
class SddConfig(BaseModel):  # line 97 — extra="forbid"; base_branch: str = "dev" (:102); hotfix_base: str = "main" (:104)
    # model validator: base_branch and hotfix_base must differ (raises ValueError → SddConfigError via load_sdd_config)
def default_sdd_config() -> SddConfig:  # line 174
def find_repo_root(start: Path | None = None) -> Path | None:  # line 179 — first dir upward holding .git (dir or file)
def load_sdd_config(root: Path | None = None) -> SddConfig:  # line 356 — root None → find_repo_root() FROM CWD (do not call with None here)

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py
def read_declared_base_branch(doc_path: Path) -> str | None:  # line 149 — never raises; None when nothing is declared
```

### Does NOT Exist
- ~~`parrot.sdd.scripts.sdd_meta.read_declared_base_branch`~~: not re-exported there. Import it
  from `parrot.knowledge.wiki.ledger.sdd_meta`.
- ~~A helper that resolves a spec from a feature slug with a ticket prefix~~: this task adds
  `_resolve_spec`. `procedure_advice.py:578` checks only the exact name.
- ~~`migrate(..., config=...)`~~ or ~~`--config`~~: the configuration always comes from the
  root.
- ~~`sdd_meta.parse()` as a safe reader~~: it raises when frontmatter declares `type` without
  `base_branch`. Never use it here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_migrate_index.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py#migrate",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#find_repo_root",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#default_sdd_config",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py#read_declared_base_branch"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Byte-stable output: keep `json.dumps(index_doc, indent=2, sort_keys=False) + "\n"` and the
  header key order (`feature`, `feature_id`, `spec`, `type`, `base_branch`, `created_at`,
  `completed_at`, `tasks`).
- Load the configuration before `dest.mkdir(...)`, so an invalid config writes nothing (AC6).
- Never call `load_sdd_config(None)`. With no root, use `default_sdd_config()` (spec §7 "cwd
  leakage").
- Store spec paths with `.as_posix()`.

### References in Codebase
- `packages/ai-parrot/src/parrot/sdd/scripts/procedure_advice.py:578`: the exact-name check
  this task generalises.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import re` and the `parrot` imports. *Why*: every symbol used comes from the Verified
   Imports.
2. Add `_resolve_spec` and `_resolve_base_branch` above `def migrate`. *Why*: the spec fixes
   them as private helpers; keeping them module-level lets the tests drive `migrate()` only.
3. Change `migrate()`'s signature and resolve root and config right after `feat_meta`. *Why*:
   the config must exist before the first write (AC6).
4. Replace the two `"base_branch": "dev"` literals and the per-feature `"spec"`, and add the
   PLAN prints. *Why*: G1–G3.
5. Add `--root` and the `SddConfigError` handling to `main()`, and update the module docstring
   usage line. *Why*: AC6, AC7.
6. Write the fixture and the 14 tests; run the Validation Commands. *Why*: AC1–AC7, AC9.

### `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` (MODIFY) — imports
```python
# occurrences: 1 (verified: grep -c 'import json' migrate_index.py)
# AFTER — insert below `import json` (verified: migrate_index.py:21)
import re
# occurrences: 1 (verified: grep -c 'from typing import Any' migrate_index.py)
# AFTER — insert below `from typing import Any` (verified: migrate_index.py:25), one blank line between
from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch
from parrot.sdd.config import (
    SddConfig,
    SddConfigError,
    default_sdd_config,
    find_repo_root,
    load_sdd_config,
)
```
**Why**: the stdlib import joins the stdlib group, and the parrot imports form their own group.
Both modules are already imported by other SDD scripts; the cost is about 0.1 s.

Also update the docstring usage line (occurrences: 1, `migrate_index.py:15`) to
`python -m scripts.sdd.migrate_index [--source PATH] [--dest DIR] [--root DIR] [--dry-run]`.

### `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` (MODIFY) — helpers
```python
# occurrences: 1 (verified: grep -c 'def migrate(source: Path, dest: Path, dry_run: bool = False) -> int:' migrate_index.py)
# BEFORE — insert above `def migrate(...)` (verified: migrate_index.py:73), two blank lines around
def _resolve_spec(root: Path | None, slug: str, declared: str | None) -> str | None:
    """Return the header ``spec`` for feature ``slug``.

    ``declared`` (monolith registry or first task) wins when non-empty. With ``root is None``
    return ``declared`` (or ``None``) without touching the filesystem. Otherwise return
    ``sdd/specs/<slug>.spec.md`` when that file exists, else the single ``sdd/specs/`` file
    whose name matches ``^[A-Z][A-Z0-9]+-[0-9]+-<re.escape(slug)>\\.spec\\.md$``, as a
    repo-relative POSIX path. Several matches: print
    ``WARN: <slug>: several specs match (<sorted names>); spec left null`` on stderr and
    return ``None``. No match: return ``None``.
    """
    if declared:
        return declared
    if root is None:
        return None
    specs = root / "sdd" / "specs"
    exact = specs / f"{slug}.spec.md"
    if exact.is_file():
        return exact.relative_to(root).as_posix()
    # FILL IN: when `specs` is a directory, collect the sorted names of the files that fully match
    #   rf"[A-Z][A-Z0-9]+-[0-9]+-{re.escape(slug)}\.spec\.md" (re.fullmatch); one match → return
    #   (specs / name).relative_to(root).as_posix(); several → print the WARN line above to
    #   sys.stderr (names joined with ", ") and return None; none → return None — bounded by AC2
    #   (a bare `customer-<slug>.spec.md` must NOT match).


def _resolve_base_branch(root: Path | None, spec: str | None, config: SddConfig) -> str:
    """Return the base branch the spec frontmatter declares, else ``config.base_branch``.

    Uses ``read_declared_base_branch(root / spec)`` when both ``root`` and ``spec`` are set;
    that call never raises, so a missing, unreadable or frontmatter-less spec falls back to
    the configuration.
    """
    if root is not None and spec:
        declared = read_declared_base_branch(root / spec)
        if declared:
            return declared
    return config.base_branch
```
**Why this shape**: the declared spec always wins, so linking stays idempotent, and the exact
name beats a ticket-prefixed one (spec §2 step 2). The base-branch helper is complete because
its contract is a two-line fallback.

### `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` (MODIFY) — `migrate()`
```python
# occurrences: 1 — REPLACE the signature line (verified: migrate_index.py:73)
def migrate(source: Path, dest: Path, dry_run: bool = False, *, root: Path | None = None) -> int:
# FILL IN: extend the docstring with the spec skeleton's `root` / `dry_run` / Raises text (spec §3 Module 1)

# occurrences: 1 (verified: grep -c '    feat_meta = _build_meta_registry(raw)' migrate_index.py)
# AFTER — insert below `    feat_meta = _build_meta_registry(raw)` (verified: migrate_index.py:87)
    if root is None:
        root = find_repo_root(source.resolve().parent)
    # Never load_sdd_config(None): it would read the current directory's repository.
    config = load_sdd_config(root) if root is not None else default_sdd_config()

# per-feature header — the anchor `"base_branch": "dev",` occurs 2 times; disambiguate with context
# REPLACE in the per-feature `index_doc` (verified: migrate_index.py:109-118):
#     "spec": meta.get("spec"),   →   "spec": spec,
#     "base_branch": "dev",       →   "base_branch": _resolve_base_branch(root, spec, config),
# with, right before `index_doc = {` (inside the `for slug in sorted(grouped):` loop):
        spec = _resolve_spec(root, slug, meta.get("spec"))
# and right after the `index_doc` dict:
        if dry_run:
            print(
                f"PLAN {slug}.json: feature_id={meta.get('feature_id') or 'null'} "
                f"base_branch={index_doc['base_branch']} spec={spec or 'null'} tasks={len(tasks)}"
            )

# orphans header (verified: migrate_index.py:131-140, the block after the orphan WARN loop):
#     "base_branch": "dev",       →   "base_branch": config.base_branch,
# and right after the `orph_doc` dict:
        if dry_run:
            print(f"PLAN _orphans.json: feature_id=null base_branch={config.base_branch} spec=null tasks={len(orphans)}")
```
**Why**: the root comes from the source path, so the default relative `--source` finds its own
repository. `default_sdd_config()` keeps fixtures outside a repository byte-identical to today
(AC4). PLAN lines go to stdout and WARNs stay on stderr (AC3).

### `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` (MODIFY) — `main()`
```python
# occurrences: 1 (verified: grep -c '    args = parser.parse_args(argv)' migrate_index.py)
# BEFORE — insert above `    args = parser.parse_args(argv)` (verified: migrate_index.py:172)
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root holding sdd/config.json and sdd/specs/ (default: discovered from --source).",
    )
# REPLACE `    return migrate(args.source, args.dest, args.dry_run)` (occurrences: 1, migrate_index.py:173) with:
    try:
        return migrate(args.source, args.dest, args.dry_run, root=args.root)
    except SddConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
```
**Why**: AC6 and AC7. Exit code 2 matches the other SDD scripts' "invalid input" code.

### `tests/sdd_scripts/test_migrate_index.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_dry_run_writes_nothing(' tests/sdd_scripts/test_migrate_index.py)
# AFTER — append at the end of the file, below `test_dry_run_writes_nothing` (verified: test_migrate_index.py:134)
# and extend the import at :10 to `from scripts.sdd.migrate_index import main, migrate`


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _spec(root: Path, name: str, base: str | None) -> None:
    """Write sdd/specs/<name> with a frontmatter that declares ``base`` (or no base_branch at all)."""
    front = "---\ntype: feature\n" + (f"base_branch: {base}\n" if base else "") + "---\n# Spec\n"
    _write(root / "sdd" / "specs" / name, front)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Git-marked repo: .git/, sdd/config.json (base master), monolith with features alpha/beta and one orphan."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    _write(root / "sdd" / "config.json", json.dumps({"base_branch": "master", "hotfix_base": "main"}))
    _write(
        root / "sdd" / "tasks" / ".index.json",
        json.dumps({"tasks": [
            {"id": "TASK-001", "feature": "alpha", "feature_id": "FEAT-001", "status": "pending"},
            {"id": "TASK-002", "feature": "beta", "feature_id": "FEAT-002", "status": "pending"},
            {"id": "TASK-003", "status": "pending"},
        ]}),
    )
    return root


def _header(root: Path, name: str) -> dict:
    return json.loads((root / "sdd" / "tasks" / "index" / name).read_text())


def test_base_falls_back_to_config(repo: Path) -> None:
    """No spec file: header base is the configured `master`, spec null."""
    # FILL IN: migrate(repo/"sdd/tasks/.index.json", repo/"sdd/tasks/index"); assert alpha header — AC1


# FILL IN: the other 13 tests of spec §4 Unit Tests, one function each, same names:
#   test_frontmatter_base_wins_over_config, test_exact_spec_match, test_ticket_prefixed_spec_match,
#   test_exact_match_preferred_over_ticket_prefix, test_ambiguous_ticket_matches_stay_null (capsys: WARN names both),
#   test_bare_suffix_not_matched, test_declared_spec_kept (monolith registry "previous_features" spec),
#   test_orphans_use_config_base, test_dry_run_prints_plan_lines (capsys stdout; dest not created),
#   test_idempotent_with_root, test_outside_repo_ignores_cwd_repo (monkeypatch.chdir(repo); source in tmp_path outside repo → base "dev"),
#   test_invalid_config_aborts_before_writing (config with an unknown key → pytest.raises(SddConfigError) from
#     parrot.sdd.config; dest not created; main([...]) == 2 and "ERROR:" in capsys.err),
#   test_main_root_flag (source copied outside the repo + --root repo → base "master") — bounded by AC1–AC7
```
**Why**: a `.git` directory is enough for `find_repo_root` (it checks `.exists()`). The config
uses `master`/`main` because `SddConfig` rejects `base_branch == hotfix_base`. The 7 existing
tests keep their outside-a-repository fixture, which is exactly the AC4 path.

### FILL IN checklist
- [ ] `migrate_index.py::_resolve_spec` — ticket-prefix matching and the WARN; bounded by AC2
- [ ] `migrate_index.py::migrate` — docstring from the spec skeleton; bounded by spec §3 Module 1
- [ ] `test_migrate_index.py` — 14 test bodies; bounded by AC1–AC7

---

## Acceptance Criteria

- [ ] AC1–AC7 of the spec hold (base from spec frontmatter, else config; orphans use the
      config; spec resolution order; PLAN lines; outside-repo behaviour unchanged; invalid
      config writes nothing and exits 2; `--root`).
- [ ] The 7 existing tests pass unchanged, and the 14 new tests pass.
- [ ] `ruff check packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py tests/sdd_scripts/test_migrate_index.py` is clean.
- [ ] No public symbol beyond the `root` keyword and `--root`; no new file; no new dependency.

## Validation Commands

- `pytest tests/sdd_scripts/test_migrate_index.py -q`

---

## Test Specification

The 14 tests are listed in spec §4 Unit Tests, with their descriptions. The blueprint above
gives the fixture, the helpers and the first test.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug scripts-migrate-index-fixes --feature-id FEAT-1041`), never on `dev`.
2. Read the spec; re-run every `grep -c` of the blueprint before editing.
3. Set the task `in-progress` in `sdd/tasks/index/scripts-migrate-index-fixes.json` and commit only that file.
4. Implement from the blueprint, completing every `FILL IN`; never change a fixed signature or path.
5. Run the Validation Commands and `ruff check` on both files.
6. Commit only the two files of this task.
7. Close with `parrot sdd task close TASK-6557 scripts-migrate-index-fixes verified`, fill the Completion Note, commit the SDD state.

---

## Completion Note


- Task: TASK-6557
- Feature: scripts-migrate-index-fixes
- Implementation SHA: 795e05c2131a26a4afda0e4531fa648306a2c509
- Closed at (UTC): 2026-12-17T14:41:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: opus · Backend: native · Model: opus · Attempts: 2 · Duration: n/a · Tokens: n/a |
