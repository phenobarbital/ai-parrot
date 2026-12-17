---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [migrate-index, per-spec-index, sdd-config, foreign-repo]
docs:
  policy: required
  pages: [wiki/sdd-tooling/sdd/PLATFORM.md]
  api_modules: [parrot.sdd.scripts.migrate_index]
---

# Feature Specification: migrate-index honours sdd/config.json and the spec frontmatter

**Feature ID**: FEAT-1041
**Date**: 2026-12-17
**Author**: Arturo Martinez (via /sdd-fix, actor agent:sdd-fix:a322509d)
**Status**: approved
**Target version**: next ai-parrot release after 3.0.1

---

## 1. Motivation & Business Requirements

> Source: ledger `issue:71ea47b2f634` (major bug), fix group `fixgroup:68f29b5df13d`, SDD lane.
> Every task of this feature carries `**Discovered-from**: \`issue:71ea47b2f634\``.

### Problem Statement

`parrot sdd docs migrate-index` splits the legacy `sdd/tasks/.index.json` monolith into
per-spec index files. Every header it writes, including `_orphans.json`, carries the literal
`"base_branch": "dev"`. It also takes `spec` only from the monolith's feature registry or the
first task. Legacy monolith tasks rarely carry `spec`, so the header says `"spec": null` even
when `sdd/specs/<feature>.spec.md` or a ticket-prefixed `sdd/specs/<KEY>-<feature>.spec.md`
exists. The script never reads `sdd/config.json` or the spec frontmatter, and `--dry-run`
prints nothing.

Observed on a downstream repository whose `sdd/config.json` and every spec frontmatter said
`base_branch: master`:
- All 7 indexes came out with `base_branch: dev` and `spec: null`, without any warning.
- `/sdd-start`, `parrot sdd launch worker` and `/sdd-done` read the index header, so worktrees
  branch from `origin/dev` and PRs target `dev`.
- A repository without a `dev` branch fails at `worktree ensure`.

### Goals
- G1. Each per-spec header's `base_branch` is the base its spec declares. Without a spec or a
  declaration it is the repository's configured `base_branch`. `_orphans.json` gets the
  configured `base_branch`.
- G2. A header's `spec` links the feature's spec when it can be resolved unambiguously:
  `sdd/specs/<slug>.spec.md`, or a single ticket-prefixed `sdd/specs/<KEY>-<slug>.spec.md`.
- G3. `--dry-run` shows every planned header before anything is written.
- G4. Current behaviour holds outside a repository: unit-test fixtures, byte-stable output, and
  the source monolith is never modified.

### Non-Goals (explicitly out of scope)
- The index `type` stays `feature`: the monolith carries no type, and hotfixes have been
  `/sdd-brief` documents since FEAT-698.
- No rewrite of per-spec indexes that already exist, and no change to spec frontmatter.
- No change to `parrot.knowledge.wiki.ledger.sdd_meta` or `parrot.sdd.config`.
- Deferred: matching specs by a bare `*-<slug>.spec.md` suffix. Slug `sync` would match
  `customer-sync.spec.md`. Revisit only if a repository names specs with a non-ticket prefix.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:27082994313155ce0c42eb4bea0ab751dbb318f5a9245eaeeac154a13e736b25 evaluation_digest=sha256:c218ad09b5c06c3206f07e198f8deb59ab863da21acbc9293cfd28582c64a5bf rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools

## 2. Architectural Design

### Overview

`migrate()` gains a repository root. Each header is resolved in three steps:

1. **Root.** Use the explicit `root`. Otherwise use `find_repo_root(source.resolve().parent)`,
   so the default `--source sdd/tasks/.index.json` resolves to the repository it lives in.
   When neither gives a root (the source is outside any git repository, as in the unit-test
   fixtures):
   - no spec lookup happens;
   - the configuration is `default_sdd_config()`, never `load_sdd_config(None)`, which would
     read the current directory's repository.
2. **Spec.**
   - A non-empty `spec` from the registry or the first task is kept as-is.
   - Otherwise, `sdd/specs/<slug>.spec.md` when that file exists.
   - Otherwise, the single file in `sdd/specs/` whose name matches
     `^[A-Z][A-Z0-9]+-[0-9]+-<re.escape(slug)>\.spec\.md$`, a Jira or FEAT key prefix such as
     `NAV-10061-apple-tickets-etl-odoo.spec.md`.
   - With several matches the spec stays `null`, and stderr gets
     `WARN: <slug>: several specs match (<names>); spec left null`.
   - With no match the spec stays `null` silently, as today.
   - The stored path is repo-relative POSIX (`sdd/specs/<name>`).
3. **Base branch.** The value `read_declared_base_branch(root / spec)` returns for the resolved
   spec, else `config.base_branch`. That function never raises. A missing, unreadable or
   frontmatter-less spec, or one that declares no base, falls back to the config.
   `_orphans.json` always takes `config.base_branch`.

The configuration is loaded once, before anything is written. An existing but invalid
`sdd/config.json` raises `SddConfigError`, which aborts the migration without writing any
file. The CLI prints `ERROR: <message>` on stderr and returns 2.

`--dry-run` prints one line per planned file on stdout, orphans included:
`PLAN <file>: feature_id=<id|null> base_branch=<branch> spec=<path|null> tasks=<n>`.
Orphan warnings stay on stderr. Nothing is written. The CLI gains `--root PATH`.

`sdd_meta.parse()` is deliberately not used. `FlowMeta` requires `base_branch`, so `parse()`
raises on frontmatter that declares `type` without it.

### Component Diagram
```
parrot sdd docs migrate-index ──→ migrate_index.main(--root) ──→ migrate(source, dest, dry_run, root=)
                                                                   │
            find_repo_root / load_sdd_config / default_sdd_config ←┤  (parrot.sdd.config)
                                       _resolve_spec(root, slug) ←─┤  (sdd/specs/ lookup)
   _resolve_base_branch → read_declared_base_branch(root / spec) ←─┘  (ledger.sdd_meta)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.sdd.config.find_repo_root` | uses | Root discovery from the source path. |
| `parrot.sdd.config.load_sdd_config` | uses | Configured `base_branch`, read once. Raises `SddConfigError` on an invalid file. |
| `parrot.sdd.config.default_sdd_config` | uses | Configuration when there is no root. |
| `parrot.knowledge.wiki.ledger.sdd_meta.read_declared_base_branch` | uses | Declared base of a spec. Never raises. |
| `parrot.sdd.cli` `docs migrate-index` | unchanged | The dispatcher passes argv to `main()`; `--root` arrives through it. |

### Data Models

No new models. The per-spec index header keeps its keys and their order: `feature`,
`feature_id`, `spec`, `type`, `base_branch`, `created_at`, `completed_at`, `tasks`.

### New Public Interfaces

`migrate()` gets a keyword-only `root: Path | None = None`, and the CLI gets `--root`. Nothing
else becomes public.

### Worktree Strategy
- Isolation: one feature worktree. The `sdd-coder` engine gives each task its own sub-worktree.
- Module dependency graph: M2 (docs) describes M1's behaviour but imports nothing from it. There
  is no edge, so they may run concurrently.
- Shared files: none. M1 owns `migrate_index.py` and its test file; M2 owns `PLATFORM.md`.
- Exclusive resources: none.
- Cross-feature dependencies: none.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: header resolution in migrate-index | R7 | `read_declared_base_branch` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:149`; `find_repo_root` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:179`; `load_sdd_config` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:356`; `default_sdd_config` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:174`; `re` (stdlib). Nothing resolves a spec by feature slug with a ticket prefix: see Does NOT Exist (query `rg -n "def (find_spec\|_find_spec\|resolve_spec\|_resolve_spec\|spec_for\|_spec_for\|spec_path_for\|_spec_path\|locate_spec)\w*\(" packages/ai-parrot/src`) | G1, G2, G3, G4; AC1–AC7 | 2 private helpers, 1 keyword parameter, the dry-run print, the `--root` flag | ~45 |
| M2: platform page | R6 | `wiki/sdd-tooling/sdd/PLATFORM.md:293` (the existing migrate_index bullet) | AC8 | rewrite of one bullet | ~6 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC ~51

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: header resolution | yes | Signatures, resolution order, regex, WARN text, PLAN line format and exit code are fixed in §2 and the skeleton below | — |
| M2: platform page | yes | Rewrite the bullet at `PLATFORM.md:293` to describe §2 Overview steps 1–3 and `--dry-run`/`--root` | — |

### Module 1: Header resolution in migrate-index
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py`; tests in `tests/sdd_scripts/test_migrate_index.py`
- **Responsibility**: resolve each header's `spec` and `base_branch` from the repository; print
  the dry-run plan; add the `--root` flag.
- **Depends on**: existing `parrot.sdd.config` and `parrot.knowledge.wiki.ledger.sdd_meta`.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py  (modifies migrate_index.py:73, :114, :136, :173)
  import re
  from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:149
  from parrot.sdd.config import (  # verified: packages/ai-parrot/src/parrot/sdd/config.py:22, :97, :174, :179, :356
      SddConfig, SddConfigError, default_sdd_config, find_repo_root, load_sdd_config,
  )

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

  def _resolve_base_branch(root: Path | None, spec: str | None, config: SddConfig) -> str:
      """Return the base branch the spec frontmatter declares, else ``config.base_branch``.

      Uses ``read_declared_base_branch(root / spec)`` when both ``root`` and ``spec`` are set;
      that call never raises, so a missing, unreadable or frontmatter-less spec falls back to
      the configuration.
      """

  def migrate(source: Path, dest: Path, dry_run: bool = False, *, root: Path | None = None) -> int:  # verified: migrate_index.py:73
      """Split the monolithic ``source`` index into per-spec files under ``dest``.

      Args:
          root: Repository root holding ``sdd/config.json`` and ``sdd/specs/``. ``None`` means
              ``find_repo_root(source.resolve().parent)``. When that is ``None`` too, no spec
              lookup happens and ``default_sdd_config()`` supplies the base, never the current
              directory's repository.
          dry_run: Write nothing. Print one line per planned file on stdout:
              ``PLAN <file>: feature_id=<id|null> base_branch=<branch> spec=<path|null> tasks=<n>``.

      Returns:
          ``0`` on success.

      Raises:
          SddConfigError: ``sdd/config.json`` exists but is invalid. Raised before any file is written.
      """

  def main(argv: list[str] | None = None) -> int:  # verified: migrate_index.py:150
      """CLI entry point. Adds ``--root PATH`` (default: discovered from ``--source``).

      Prints ``ERROR: <message>`` on stderr and returns ``2`` on ``SddConfigError``.
      """
  ```

### Module 2: Platform page
- **Path**: `wiki/sdd-tooling/sdd/PLATFORM.md`
- **Responsibility**: replace the bullet at line 293 with the header resolution order of §2
  Overview: root, spec, base branch, orphans. Also document the `--dry-run` PLAN lines and
  `--root`.
- **Depends on**: none. It describes M1's behaviour and imports nothing.
- **Interface Skeleton**: none (documentation only).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_base_falls_back_to_config` | M1 | Repository with config `base_branch: master` and no spec file: header base `master`, spec `null`. |
| `test_frontmatter_base_wins_over_config` | M1 | Spec declares `base_branch: release`; config says `master`; header base `release`. |
| `test_exact_spec_match` | M1 | `sdd/specs/<slug>.spec.md` exists: header `spec` is `sdd/specs/<slug>.spec.md`. |
| `test_ticket_prefixed_spec_match` | M1 | Only `sdd/specs/NAV-10061-<slug>.spec.md` exists: it is linked, and its declared base is used. |
| `test_exact_match_preferred_over_ticket_prefix` | M1 | Both files exist: the exact one wins. |
| `test_ambiguous_ticket_matches_stay_null` | M1 | Two ticket-prefixed matches: spec `null`, and the stderr WARN names both files. |
| `test_bare_suffix_not_matched` | M1 | Only `sdd/specs/customer-<slug>.spec.md` exists: spec `null`, no WARN. |
| `test_declared_spec_kept` | M1 | Registry `spec` set: kept even when another file would match, and its frontmatter base is used. |
| `test_orphans_use_config_base` | M1 | `_orphans.json` carries the configured base. |
| `test_dry_run_prints_plan_lines` | M1 | One `PLAN` line per planned file on stdout, orphans included; nothing written; WARNs stay on stderr. |
| `test_idempotent_with_root` | M1 | Two runs with a root produce byte-identical files. |
| `test_outside_repo_ignores_cwd_repo` | M1 | Source outside any repository, cwd inside a repository whose config says `master`: header base `dev`. |
| `test_invalid_config_aborts_before_writing` | M1 | Invalid `sdd/config.json`: `migrate()` raises `SddConfigError`, `dest` is not created, and `main()` returns 2 with `ERROR:` on stderr. |
| `test_main_root_flag` | M1 | `main(["--source", …, "--dest", …, "--root", <repo>])` uses that root. |

The 7 existing tests in `tests/sdd_scripts/test_migrate_index.py` stay unchanged and pass. Their
source is outside any repository, so the output is the same as today.

### Integration Tests
| Test | Description |
|---|---|
| `tests/sdd_scripts/test_migrate_index.py` (whole file) | Runs `migrate()` and `main()` end to end against tmp repositories (a `.git` directory, `sdd/config.json` and `sdd/specs/`). |

### Validation Contract

tests:
- tests/sdd_scripts/test_migrate_index.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git-marked repository: .git/, sdd/config.json (base_branch master), sdd/specs/, sdd/tasks/.index.json."""
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] AC1: In a repository, a header's `base_branch` is the resolved spec's declared base, else
      the configured `base_branch`. `_orphans.json` uses the configured base.
- [ ] AC2: Spec resolution follows §2 step 2: the declared spec is kept; the exact
      `<slug>.spec.md` beats a single ticket-prefixed match; several matches leave `null` with
      the stderr WARN; a bare `*-<slug>` suffix never matches.
- [ ] AC3: `--dry-run` prints one `PLAN` line per planned file on stdout, in the §2 format, and
      writes nothing. Orphan warnings stay on stderr.
- [ ] AC4: With the source outside any repository, the output is identical to today's,
      whatever the current directory. The 7 existing tests pass unchanged.
- [ ] AC5: Re-running produces byte-identical files, and the source monolith is never modified.
- [ ] AC6: An invalid `sdd/config.json` raises `SddConfigError` before any file is written; the
      CLI prints `ERROR: <message>` and exits 2.
- [ ] AC7: `--root` overrides root discovery.
- [ ] AC8: `wiki/sdd-tooling/sdd/PLATFORM.md` describes the resolution order and the
      `--dry-run`/`--root` behaviour.
- [ ] AC9: `pytest tests/sdd_scripts/test_migrate_index.py` passes, and `ruff check` is clean on
      the changed Python files.
- [ ] No breaking change to `migrate()` callers: the new parameter is keyword-only with a
      default.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:149
from parrot.sdd.config import SddConfig        # verified: packages/ai-parrot/src/parrot/sdd/config.py:97
from parrot.sdd.config import SddConfigError   # verified: packages/ai-parrot/src/parrot/sdd/config.py:22
from parrot.sdd.config import default_sdd_config  # verified: packages/ai-parrot/src/parrot/sdd/config.py:174
from parrot.sdd.config import find_repo_root   # verified: packages/ai-parrot/src/parrot/sdd/config.py:179
from parrot.sdd.config import load_sdd_config  # verified: packages/ai-parrot/src/parrot/sdd/config.py:356
from scripts.sdd.migrate_index import migrate  # tests only — verified: tests/sdd_scripts/test_migrate_index.py:10 (shim scripts/sdd/migrate_index.py aliases parrot.sdd.scripts.migrate_index)
```

Importing `parrot.knowledge.wiki.ledger.sdd_meta` costs about 0.1 s (measured on `fe2fadfceb`).
`parrot.sdd.scripts.sdd_meta` already re-exports from that module, so it is an accepted
dependency for SDD scripts.

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py
def _completed_at_of_group(tasks: list[dict[str, Any]]) -> str | None:  # line 28
def _build_meta_registry(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:  # line 42
def migrate(source: Path, dest: Path, dry_run: bool = False) -> int:  # line 73
def main(argv: list[str] | None = None) -> int:  # line 150

# packages/ai-parrot/src/parrot/sdd/config.py
class SddConfigError(ValueError):  # line 22
class SddConfig(BaseModel):  # line 97
    base_branch: str = "dev"  # line 102
    hotfix_base: str = "main"  # line 104
def default_sdd_config() -> SddConfig:  # line 174
def find_repo_root(start: Path | None = None) -> Path | None:  # line 179 — walks up to the first dir holding .git (dir or file)
def load_sdd_config(root: Path | None = None) -> SddConfig:  # line 356 — root None → find_repo_root() from CWD; missing file → defaults; invalid → SddConfigError

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py
def read_declared_base_branch(doc_path: Path) -> str | None:  # line 149 — None for missing/unreadable/no frontmatter/blank; never raises
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `migrate(..., root=)` | `find_repo_root(source.resolve().parent)` | call | `packages/ai-parrot/src/parrot/sdd/config.py:179` |
| `migrate(..., root=)` | `load_sdd_config(root)` / `default_sdd_config()` | call | `packages/ai-parrot/src/parrot/sdd/config.py:356`, `:174` |
| `_resolve_base_branch` | `read_declared_base_branch(root / spec)` | call | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/sdd_meta.py:149` |
| `parrot sdd docs migrate-index` | `migrate_index.main(argv)` | CLI dispatch table | `packages/ai-parrot/src/parrot/sdd/cli.py:374` |

### Does NOT Exist (Anti-Hallucination)
- ~~A helper that resolves a spec file from a feature slug with a ticket prefix~~. Query:
  `rg -n "def (find_spec|_find_spec|resolve_spec|_resolve_spec|spec_for|_spec_for|spec_path_for|_spec_path|locate_spec)\w*\(" packages/ai-parrot/src`.
  It found only import-hook `find_spec` methods. `parrot/sdd/scripts/procedure_advice.py:578`
  checks only the exact `sdd/specs/<feature>.spec.md`.
- ~~`read_declared_base_branch` re-exported from `parrot.sdd.scripts.sdd_meta`~~: it is not in
  that module's import list. Import it from `parrot.knowledge.wiki.ledger.sdd_meta`.
- ~~A `--root` option or `root` parameter in `migrate_index`~~: both are added by this feature.
- ~~`sdd_meta.parse()` as a safe frontmatter reader~~: it raises `ValidationError` when the
  frontmatter lacks `base_branch`. Do not use it here.

### Edit Sites (Blueprint Anchors)

Verified against: `fe2fadfceb`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | `from typing import Any` (add `re` and the two parrot imports) | `migrate_index.py:25` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | `def migrate(source: Path, dest: Path, dry_run: bool = False) -> int:` | `migrate_index.py:73` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | per-feature header: `"spec": meta.get("spec"),` / `"type": "feature",` / `"base_branch": "dev",` / `"created_at": meta.get("created_at"),` | `migrate_index.py:112-115` | `"base_branch": "dev",` ×2: use this context |
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | orphans header: `"spec": None,` / `"type": "feature",` / `"base_branch": "dev",` / `"created_at": None,` | `migrate_index.py:134-137` | `"base_branch": "dev",` ×2: use this context |
| `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py` | MODIFY | `    return migrate(args.source, args.dest, args.dry_run)` | `migrate_index.py:173` | 1 |
| `tests/sdd_scripts/test_migrate_index.py` | MODIFY | `def test_dry_run_writes_nothing(monolith: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:` (append new fixture and tests after it) | `test_migrate_index.py:134` | 1 |
| `wiki/sdd-tooling/sdd/PLATFORM.md` | MODIFY | ``- `scripts/sdd/migrate_index.py` — one-time split of the legacy`` | `PLATFORM.md:293` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep the module's style: stdlib `argparse` CLI, `print(..., file=sys.stderr)` for warnings,
  `json.dumps(index_doc, indent=2, sort_keys=False) + "\n"` for byte-stable output.
- Load the configuration once, before the first write, so an invalid config leaves nothing
  half-written.
- Google-style docstrings and type hints on every new function (`codebase-conventions.md`).

### Known Risks / Gotchas
- **cwd leakage.** `load_sdd_config(None)` resolves from the current directory. With no root,
  use `default_sdd_config()`. `test_outside_repo_ignores_cwd_repo` guards this.
- **Spec base vs config base.** A spec may declare a base that differs from the config (for
  example `staging` during a freeze). The spec wins, the same precedence `sdd_meta.parse()`
  uses for frontmatter over config.
- **Legacy hotfix specs.** A legacy spec declaring the hotfix base gets a `feature` header on
  that base, because `type` is a non-goal. The `--dry-run` PLAN line makes it visible.
- **Paths.** Store spec paths with `as_posix()` so headers are identical on Windows.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | None new. `yaml` and `pydantic` arrive through `parrot.knowledge.wiki.ledger.sdd_meta`, already a dependency of the SDD scripts. |

---

## Consequences

<!-- decision-audit: input_digest=sha256:27082994313155ce0c42eb4bea0ab751dbb318f5a9245eaeeac154a13e736b25 evaluation_digest=sha256:c218ad09b5c06c3206f07e198f8deb59ab863da21acbc9293cfd28582c64a5bf rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/scripts-migrate-index-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: foreign-repo, migrate-index, per-spec-index, sdd-config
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
      "foreign-repo",
      "migrate-index",
      "per-spec-index",
      "sdd-config"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/thephoenixbird/TROC/projects/ai-parrot/sdd/specs/scripts-migrate-index-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:c218ad09b5c06c3206f07e198f8deb59ab863da21acbc9293cfd28582c64a5bf",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:27082994313155ce0c42eb4bea0ab751dbb318f5a9245eaeeac154a13e736b25",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

No open questions. The resolution rules come from `issue:71ea47b2f634` "Expected", narrowed
to ticket-prefixed names in Non-Goals.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document: the source is a ledger issue
> routed by /sdd-fix) · Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/PLATFORM.md` — update: the migrate_index bullet describes how
    headers are resolved (root, spec, base branch, orphans) and the `--dry-run` PLAN lines.
- **API modules**:
  - `parrot.sdd.scripts.migrate_index`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-17 | Arturo Martinez (via /sdd-fix) | Initial spec from issue:71ea47b2f634 |
