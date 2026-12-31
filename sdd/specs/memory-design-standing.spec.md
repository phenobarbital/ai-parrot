---
jira: NAV-11112
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [memory, standing-memory, conventions, sdd-installer, sdd-coder]
docs:
  policy: required
  pages:
    - wiki/memory/standing-memory.md
    - wiki/sdd-tooling/sdd/generated-conventions.md
  api_modules:
    - parrot.memory.standing
    - parrot.sdd.conventions
---

# Feature Specification: Standing store and installer-generated conventions

**Feature ID**: FEAT-1104
**Date**: 2026-12-31
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

> Spec 1 of 2 from `sdd/proposals/memory-design-standing.proposal.md`. This spec covers the store
> and the conventions generator. The agent prompt layer, the tools, the coder brief field, the
> proposal write path and `/sdd-reflect` belong to a second spec with its own feature id.

---

## 1. Motivation & Business Requirements

### Problem Statement

A norm ("never import `requests`", "tests live next to their distribution") must always be in
front of a coder. Today the only always-present text is `codebase-conventions.md`, and it has
three problems:

1. **It is written by hand, three times.** `.agent/rules/`, `.claude/rules/` and the package copy
   `flows/_rules_data/` must stay byte-identical (a test enforces it). They were edited together
   four times in three and a half months.
2. **A new repository gets nothing.** `parrot sdd install` only reports that the file is missing
   (`project_conventions_gaps`) and prints how to write it by hand. Until someone does, every coder
   seat receives a neutral block.
3. **It is all-or-nothing.** A Svelte task receives the Cython and PyO3 rules, because
   `load_project_conventions` has no scoping.

There is also no store for the repository's own rules that a tool can read, lint or cap.

### Goals

- **G1** A file store for standing notes (`sdd/standing/notes/<id>.md`) with a generated
  `sdd/standing/INDEX.md`, readable with Pydantic, PyYAML and the standard library only.
- **G2** Hard caps on project notes (60 notes, 800 index tokens). Exceeding a cap is a lint
  failure, never a truncation.
- **G3** Rule packs shipped with the package (`python`, `cython`, `rust-pyo3`,
  `svelte5-typescript`), plus packs from a user directory `~/.parrot/rules/packs/`.
- **G4** Deterministic stack detection with no model, over `git ls-files`, that selects packs and
  reads parameters (line length, lint, format and test commands) from the repository's real
  configuration.
- **G5** `parrot sdd install` generates `codebase-conventions.md` from the selected packs and the
  project notes, with one render for every copy.
- **G6** A generated file that was edited by hand, or a hand-written file the installer never
  wrote, is not overwritten: the installer skips it and warns.
- **G7** `load_project_conventions(files=...)` drops the sections that apply to none of the task's
  files, and the four dispatchers that inject conventions pass the task's files.
- **G8** `wikitoolkit standing index` and `wikitoolkit standing lint`.
- **G9** Coder file tools refuse writes under `sdd/standing/`. The engine refuses to stage
  or merge changes there, including moves out of the directory.
- **G10** ai-parrot's own conventions file is migrated: language sections become packs, repository
  sections become project notes, and the import rows of the "Forbidden" table leave the prompt.
- **G11** `sdd/CONVENTIONS.md` is pre-filled from the detected stack while it is still the
  unedited seed.

### Non-Goals (explicitly out of scope)

- The agent prompt layer (`build_standing_layer`), `AgentMemoryConfig.enable_standing`,
  `StandingMemoryToolkit`, the `standing_memory` brief field, `standing_proposals`,
  `coder_propose_standing`, `/sdd-reflect` and `wikitoolkit standing import`: Spec 2.
- Changing the global `keep_edits` default of `parrot sdd install`.
- Changing the wiki host installers that write the `AGENTS.md` / `GEMINI.md` blocks. They read the
  generated file through `load_project_conventions(root)` on their next run.
- Injecting conventions into Claude coder seats. They keep reading `.claude/rules/` through the
  host, unscoped; scoped delivery to them is the brief field of Spec 2.
- Retiring the package copy `flows/_rules_data/`. `cwd=None` is reachable in production.
- Deferred: `StandingProposal`, `StandingStore.propose` and the pending file — built with the
  write path in Spec 2.
- Deferred: `StandingConfig` (agent-side settings) — built with the prompt layer in Spec 2.
- Deferred: `--adopt`, importing hand edits of a generated file as project notes — it needs a
  model to split prose into notes, so it ships with `wikitoolkit standing import` in Spec 2.
- Deferred: a lint check that suggests retiring a note whose `probe` maps to an enforced linter
  rule — justified when notes with probes exist; the import rows are retired by the migration.
- Deferred: a lint check that resolves symbols named in a rule — justified when stale-symbol notes
  are observed.
- Deferred: `wikitoolkit standing lint` as a `/sdd-done` gate — justified when Spec 2 adds the
  approval path; until then a repository test and the installer run the lint.
- Deferred: a dedicated wiki category for notes — justified when note pages need a filter of their
  own; tracked notes are already ingested as `document` pages.
- Deferred: a declarative detection language in pack manifests beyond signals and file globs —
  justified when a user pack needs a condition the built-in signals cannot express.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:1c40a34afc6a39044aa598240a2ae66bb6cb2fba6210319ac1ddf76a59379e8a evaluation_digest=sha256:97932add4702ac7275e348011edd73fda91ec53bca69099da8f965957cc7456b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**The store.** A standing note is one markdown file with YAML frontmatter under
`sdd/standing/notes/`. `StandingStore` reads the directory; it never writes a note. The store is
sync file I/O and imports only Pydantic, PyYAML (already a base dependency) and the standard
library. `sdd/standing/INDEX.md` is a deterministic projection: one `- [id] rule` line per active
note, sorted by `kind`, then `id`.

**Packs.** A pack is one YAML file holding a manifest and its notes. Packaged packs live in
`parrot/sdd/conventions/packs/<name>.yaml`; user packs in `~/.parrot/rules/packs/<name>.yaml`.
A user pack with the name of a packaged pack replaces it, and the install prints a warning that
names the replaced pack. An invalid pack is skipped with a warning and never stops an install; an
invalid user pack does not remove the packaged pack of the same name. Pack notes are not copied into the
repository: the generated conventions file is their only projection.

Packs do not live under `sdd/_assets/`. That tree holds install targets, its manifest is generated
by `scripts/sdd/check_asset_sync.py`, and a test pins that no rule file other than
`worktree-management.md` ships from it.

**Detection.** `detect_stack(root)` returns a `StackProfile` of sorted **signals** (`python`,
`cython`, `rust`, `pyo3`, `svelte5`, `typescript`, `uv`, `pnpm`) and **params**. A pack is selected
when every signal in its `detect.signals` is present and, when `detect.any_files` is not empty, at
least one tracked file matches. The census is `git ls-files`; outside a git repository only the
configuration files at the root are read and a warning says so.

**Generation.** `render_conventions` produces one text. Project notes come first, grouped by their
`section` and sorted by section title; selected packs follow, sorted by pack name. Each note renders
as a bullet with its `rule`, followed by its body as continuation lines. A project note with
`overrides: <pack-note-id>` removes that pack note. A section whose notes all declare `applies_to`
is preceded by a marker line:

```
<!-- standing:section applies_to="**/*.pyx,**/*.pxd,**/*.pxi" -->
```

The render is refused when it exceeds 8,000 bytes, the prompt budget an existing test already
enforces on the package copy.

**Ownership.** The installer records the sha256 of each generated file under a new receipt key,
`generated`, and the selected packs under `packs`. On the next install:

| State of the target | Action |
|---|---|
| missing | write |
| on-disk hash equals the recorded hash | write the fresh render |
| on-disk hash differs from the recorded hash (edited) | skip and warn |
| exists and was never recorded (hand-written) | skip and warn |

`--regenerate-conventions` replaces an edited or hand-written conventions file only with a
valid, non-empty render. The global `keep_edits` policy for packaged assets is untouched.
An empty render on first install creates no rules. On reinstall, retire only unchanged,
receipt-owned rules in the selected targets. This restores the neutral fallback when the
last rule disappears. Preserve edited and unrecorded files, even with the flag.

Targets: `.agent/rules/codebase-conventions.md` always, `.claude/rules/codebase-conventions.md`
when the `claude` host is selected, and every path in the new `conventions_extra_targets` list of
`sdd/config.json` that passes M10 and M7 validation. Manifest targets (including seeds),
standing inputs and the index are reserved. ai-parrot lists its package copy there and
commits the generated hashes with all three copies.

**Scoping.** `load_project_conventions(cwd, *, names, files=None)` always strips marker lines.
With a non-empty `files`, it drops every marked section whose globs match none of them. An empty
or missing `files` filters nothing. The four dispatchers pass the paths listed in the task file.

**Lint.** `lint_store` reports errors for an invalid note, a duplicate id, more than 60 active
notes, an index over 800 tokens (`len(text) // 4`), two rules whose normalized token sets overlap
by 0.8 or more, an `overrides` whose target is in no available pack, a `source: adr:<id>` whose
decision is missing or not accepted, and an `INDEX.md` that differs from the render. It warns on an
`applies_to` glob that matches no tracked file. Install and dry-run validate the full store
before any writes. Only `index-drift` is repairable by the installer. Other errors abort the
install and preserve the last valid projections and receipt.

**Wiki plane.** A tracked note is already discovered by `wikitoolkit build` as a `document` page,
because every tracked `.md` file is. No ingest code is added.

### Component Diagram

```
sdd/standing/notes/*.md ──→ StandingStore ──→ render_index ──→ sdd/standing/INDEX.md
                                 │                 │
                                 │                 └──→ lint (caps, duplicates, overrides, ADR)
                                 ▼
packs/*.yaml ──→ load_packs ──→ select_packs ◄── detect_stack(root) ──→ StackProfile
(package + ~/.parrot)            │
                                 ▼
                         render_conventions ──→ generate_conventions ──→ .agent/rules/…md
                                                     │   (receipt: generated, packs)   .claude/rules/…md
                                                     │                                 extra targets
                                                     ▼
                              load_project_conventions(cwd, files=) ──→ codex / llm / google seats
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `install_sdd_integration` | calls | apply the preflighted conventions plan once before saving the receipt |
| `load_receipt` / `_empty_receipt` | extends | two optional keys, `generated` and `packs`; schema version stays 1 |
| `plan_install` | extends | validates targets and store, shows rule and index actions in `--dry-run` |
| `install_sdd_integration` dispatch loop | extends | separates conventions actions from manifest actions before looking up targets |
| `project_conventions_gaps` | extends | third cause: detected packs differ from the recorded ones |
| `load_project_conventions` | extends | keyword-only `files` |
| four coder dispatchers | call change | pass `files=task_files_for_brief(brief, cwd)` |
| `refuse_protected_write`, `PROTECTED_SDD_PREFIXES`, engine | extends | shared standing path guard, pre-write checks and both sides of renames |
| `SddConfig` | extends | `conventions_extra_targets` |
| `wiki` click group | extends | lazy `standing` group |
| `parse_adr` | uses | resolves `source: adr:<id>` without a wiki store |

### Data Models

```python
class StandingNote(BaseModel):
    id: str                    # ^[a-z][a-z0-9-]{0,63}$
    rule: str                  # one line, at most 160 characters
    kind: Literal["rule", "preference", "pitfall", "pointer"] = "rule"
    section: str | None = None
    applies_to: list[str] = []
    status: Literal["active", "retired"] = "active"
    source: str = "human"      # human | reflect | promoted:<id> | pack:<name>@<version> | adr:<id>
    approved_by: str | None = None
    created: date | None = None
    probe: str | None = None
    overrides: str | None = None
    body: str = ""

class RulePack(BaseModel):
    name: str
    version: int
    title: str
    detect: PackDetect         # signals: list[str], any_files: list[str]
    applies_to: list[str] = []
    params: dict[str, str] = {}
    notes: list[StandingNote]
    origin: Literal["package", "user"] = "package"

class StackProfile(BaseModel):
    signals: list[str]
    params: dict[str, str]
    source_roots: list[str] = []
    test_roots: list[str] = []
```

### New Public Interfaces

`parrot.memory.standing`: `StandingNote`, `StandingStore`, `StandingLintReport`, `LintFinding`,
`render_index`, `parse_note`.
`parrot.sdd.conventions`: `RulePack`, `PackDetect`, `StackProfile`, `detect_stack`, `load_packs`,
`select_packs`, `render_conventions`, `generate_conventions`, `GeneratedOutcome`.
CLI: `parrot sdd install --regenerate-conventions`, `wikitoolkit standing index`,
`wikitoolkit standing lint`.

### Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (`render_index` takes `StandingNote`); M3 → M1, M2 (lint renders the index).
  - M4 → M1 (`RulePack.notes` is a list of `StandingNote`).
  - M6 → M1, M4, M5 (`render_conventions` takes notes, packs and a `StackProfile`).
  - M7 → M2, M3, M6, M9, M10 (index, lint, render, ADR resolver and extra targets).
  - M8 has no edge to M1–M7: it reads marker lines, which are a text contract fixed in this spec.
  - M9 → M1, M2, M3, M4, M5 (including the tracked file census).
  - M12 → M7, M8, M9 (the migration runs the generator and the lint).
  - M11 → M12: the protection lands **after** the migration, because the migration task creates
    files under `sdd/standing/` and a protected prefix is neither writable nor staged for a coder.
  - M13 → M7, M9.
  - M5 and M10 have no edge to another module.
- **Shared files**: `sdd/installer.py` (M7 only), `flows/conventions.py` (M8 only),
  `packages/ai-parrot/pyproject.toml` (M4 only). M8 and M11 share `fidelity.py` and
  `dispatchers/llm.py`. M12 separates those edits in dependency order.
- **Exclusive resources**:
  - M11 edits `.claude/agents/sdd-coder.md` and its three twins. These are protected agent files:
    a sandboxed worker cannot edit them, so the edit is applied from the host, followed by
    `scripts/sdd/check_asset_sync.py --write`. Its task is `parallel: false`.
  - M12 rewrites the three conventions copies, which review checkpoints hash, and the tracked
    receipt. Run it alone (`parallel: false`) after M7–M9 and before M11.
- **Cross-feature dependencies**: none. Spec 2 depends on this spec.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: standing models and store | R7 | `yaml` (PyYAML) — `packages/ai-parrot/pyproject.toml:58`; `_strip_frontmatter` shape — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:31`. Nothing reads a note: Does NOT Exist `parrot.memory.standing` (query: `ls packages/ai-parrot/src/parrot/memory`) | G1; AC1, AC2 | 1 model, 1 parser, 1 store class | ~150 |
| M2: index render | R7 | `StandingNote` (M1). Does NOT Exist `render_index` (query: `grep -rl render_index packages/ai-parrot/src/parrot`) | G1, G2; AC3 | 2 functions | ~35 |
| M3: lint | R7 | `re` (stdlib). Does NOT Exist `StandingLintReport` (query: `grep -rl StandingLint packages/ai-parrot/src/parrot`) | G2; AC4, AC5, AC6 | 2 models, 1 function | ~130 |
| M4: rule packs | R7 | `yaml` (PyYAML) — `packages/ai-parrot/pyproject.toml:58`; `importlib.resources.files` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:57`. Does NOT Exist `parrot/sdd/conventions/` (query: `ls packages/ai-parrot/src/parrot/sdd`) | G3; AC7, AC8, AC41 | 2 models, 2 functions, 4 pack files | ~110 |
| M5: stack detection | R7 | `_read_pyproject` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1615`; `_git_out` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:1225`; `tomllib`, `json` (stdlib). Does NOT Exist `detect_stack` (query: `grep -rl detect_stack packages/ai-parrot/src/parrot`) | G4; AC9, AC10 | 1 model, 1 function | ~150 |
| M6: conventions render | R7 | `string.Template` (stdlib). Does NOT Exist `render_conventions` (query: `grep -rl render_conventions packages/ai-parrot/src/parrot`) | G5; AC11, AC12, AC13, AC41 | 1 function, 2 constants | ~110 |
| M7: generation and ownership | R7 | `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) | G2, G5, G6, G11; AC14–AC19, AC31, AC36–AC38 | 1 model, planning and application helpers, installer call sites | ~280 |
| M8: file scoping | R7 | `load_project_conventions` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:61`; `parse_task_files` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207`; `re` (stdlib). Does NOT Exist a `files` parameter (query: `sed -n '61,65p' packages/ai-parrot/src/parrot/flows/conventions.py`) | G7; AC20, AC21, AC22 | 1 parameter, 2 private helpers, 1 helper, 4 call sites | ~75 |
| M9: `wikitoolkit standing` | R7 | `LazyGroup` registration — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:2750`; `parse_adr` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/parser.py:252`; `discover_repo_files` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py:369`. Does NOT Exist a `standing` group (query: `grep -l standing packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`) | G8; AC23, AC24, AC25 | 1 click group, 2 commands, 1 resolver | ~95 |
| M10: extra targets setting | R6 | `SddConfig` — verified: `packages/ai-parrot/src/parrot/sdd/config.py:102` | G5; AC26, AC36 | 1 field, 1 validator | ~22 |
| M11: protect `sdd/standing/` | R7 | `refuse_protected_write` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27`, `_dirty_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786`. Does NOT Exist `STANDING_PREFIX` (query: `rg STANDING_PREFIX packages/ai-parrot/src/parrot/flows/dev_loop`) | G9; AC27, AC39 | shared prefix, write and delivery guards, 4 prose edits | ~45 |
| M12: ai-parrot migration | R7 | the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) | G10; AC28–AC30, AC40, AC42 | notes, generated copies, receipt and migration tests | ~0 |
| M13: documentation | R7 | Does NOT Exist `wiki/memory/standing-memory.md` (query: `ls wiki/memory wiki/sdd-tooling/sdd`) | AC32 | 2 wiki pages | ~0 |

Totals: 13 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 12 · deferred 8 · est. new LOC ~1202

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that
  is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model fields, id pattern, 160-character cap, parser errors (§2, skeleton) | |
| M2 | yes | line format `- [id] rule`, sort key, `len(text) // 4` | |
| M3 | yes | finding codes and severities listed in the skeleton | |
| M4 | no | | the wording of the four packs is authored from today's file and reviewed in M12 |
| M5 | yes | signal names and the source of each param (skeleton table) | |
| M6 | yes | header text, marker format, ordering, byte budget | |
| M7 | no | | touches `installer.py`, the most contended file; receipt semantics need care |
| M8 | yes | marker regex, glob semantics, call-site form | |
| M9 | yes | command names, exit codes, output lines | |
| M10 | yes | field name, validator rule | |
| M11 | no | | protected agent files, applied from the host |
| M12 | no | | content migration reviewed by the owner |
| M13 | yes | page paths and outlines (§10) | |

### Module 1: Standing models and store
- **Path**: `packages/ai-parrot/src/parrot/memory/standing/__init__.py`, `packages/ai-parrot/src/parrot/memory/standing/models.py`,
  `packages/ai-parrot/src/parrot/memory/standing/store.py`
- **Responsibility**: the note model, the frontmatter parser and a read-only store.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/standing/models.py  (new)
  NOTE_ID_PATTERN: str = r"^[a-z][a-z0-9-]{0,63}$"
  MAX_RULE_CHARS: int = 160

  class StandingNote(BaseModel):
      """One standing note. `extra="forbid"`; `id` matches NOTE_ID_PATTERN; `rule` is a single
      line of at most MAX_RULE_CHARS characters. Fields as in §2 Data Models."""

  class StandingNoteError(ValueError):
      """A note file that cannot be parsed or validated. Carries the path."""

  def parse_note(text: str, *, path: str = "") -> StandingNote:
      """Parse a markdown note: a YAML frontmatter block (`yaml.safe_load`) and a body.

      Raises:
          StandingNoteError: no frontmatter, frontmatter that is not a mapping, or a field that
              fails validation. Untrusted input: never evaluates anything but safe YAML.
      """

  # packages/ai-parrot/src/parrot/memory/standing/store.py  (new)
  class StandingStore:
      """Read-only view of `<root>/notes/*.md`. Sync file I/O; never writes a note."""

      def __init__(self, root: Path) -> None:
          """`root` is the standing directory, e.g. `<repo>/sdd/standing`."""

      @property
      def notes_dir(self) -> Path: ...
      @property
      def index_path(self) -> Path: ...

      def load(self) -> tuple[list[StandingNote], list[StandingNoteError]]:
          """Every note under `notes_dir`, sorted by id, plus the files that failed to parse.
          A missing directory yields two empty lists. The file stem must equal the note id."""

      def notes(self) -> list[StandingNote]:
          """Active, valid notes sorted by (kind, id). Invalid files are left to `lint`."""

      def read(self, note_id: str) -> StandingNote | None:
          """One note by id, or None. `note_id` is checked against NOTE_ID_PATTERN before any
          path is built, so it cannot traverse out of `notes_dir`."""
  ```

### Module 2: Index render
- **Path**: `packages/ai-parrot/src/parrot/memory/standing/render.py`
- **Responsibility**: the deterministic `INDEX.md` projection and its token estimate.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/standing/render.py  (new)
  INDEX_HEADER: str = "<!-- generated by `wikitoolkit standing index` — do not edit -->"

  def render_index(notes: Sequence[StandingNote]) -> str:
      """INDEX_HEADER, then one `- [id] rule` line per active note sorted by (kind, id), then a
      final newline. Pure. Notes whose source starts with `pack:` are left out."""

  def estimate_index_tokens(text: str) -> int:
      """`len(text) // 4`. Deterministic on purpose: the cap must not depend on a tokenizer."""
  ```

### Module 3: Lint
- **Path**: `packages/ai-parrot/src/parrot/memory/standing/lint.py`
- **Responsibility**: the cap and consistency checks.
- **Depends on**: Modules 1, 2
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/standing/lint.py  (new)
  MAX_NOTES: int = 60
  MAX_INDEX_TOKENS: int = 800
  DUPLICATE_OVERLAP: float = 0.8

  class LintFinding(BaseModel):
      code: Literal["invalid-note", "duplicate-id", "too-many-notes", "index-over-budget",
                    "near-duplicate", "override-missing", "adr-missing", "adr-not-accepted",
                    "index-drift", "stale-glob"]
      severity: Literal["error", "warning"]   # only stale-glob is a warning
      note_id: str = ""
      message: str

  class StandingLintReport(BaseModel):
      findings: list[LintFinding] = []
      @property
      def ok(self) -> bool:
          """True when no finding has severity `error`."""

  def lint_store(
      store: StandingStore,
      *,
      pack_note_ids: Collection[str] = (),
      adr_status: Callable[[str], str | None] | None = None,
      tracked_files: Sequence[str] | None = None,
  ) -> StandingLintReport:
      """Run every check of §2 Overview "Lint".

      `adr_status(decision_id)` returns the decision's source status or None when it does not
      exist; with `adr_status=None` the two ADR checks are skipped. With `tracked_files=None` the
      stale-glob check is skipped. Check index drift against render_index, including an empty
      active set. Skip that check only if both notes directory and index are absent.
      Overlap is |A ∩ B| / min(|A|, |B|) over lowercased word tokens
      of the two rules. Never raises on a bad note: it becomes an `invalid-note` finding.
      """
  ```

### Module 4: Rule packs
- **Path**: `packages/ai-parrot/src/parrot/sdd/conventions/__init__.py`, `packages/ai-parrot/src/parrot/sdd/conventions/packs.py`,
  `packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml`, `packages/ai-parrot/src/parrot/sdd/conventions/packs/cython.yaml`,
  `packages/ai-parrot/src/parrot/sdd/conventions/packs/rust-pyo3.yaml`,
  `packages/ai-parrot/src/parrot/sdd/conventions/packs/svelte5-typescript.yaml`; modifies `packages/ai-parrot/pyproject.toml`
  (package data pattern `conventions/packs/*.yaml`)
- **Responsibility**: the pack model, loading packaged and user packs, selecting by profile.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/conventions/packs.py  (new)
  USER_PACKS_DIR: Path = Path.home() / ".parrot" / "rules" / "packs"

  class PackDetect(BaseModel):
      signals: list[str] = []
      any_files: list[str] = []

  class RulePack(BaseModel):
      """One pack. `extra="forbid"`. Every note gets `source = f"pack:{name}@{version}"` and,
      when it declares none, the pack's `applies_to`. Every `$name` placeholder used by a note
      must have a default in `params`. Validate both rule and body with string.Template
      syntax, including `${name}`. Reject malformed placeholders. An escaped `$$` means a
      literal dollar and needs no default."""

  def load_packs(user_dir: Path | None = USER_PACKS_DIR) -> tuple[list[RulePack], list[str]]:
      """Packaged packs (`importlib.resources.files("parrot.sdd.conventions") / "packs"`), then
      user packs from `user_dir` (None disables them). Returns the packs sorted by name and a
      list of warnings. A valid user pack whose name equals a packaged pack replaces it, with a
      warning naming the pack. A file that is not safe YAML or fails validation is skipped with a
      warning and replaces nothing; never raises.
      User pack files are untrusted input: `yaml.safe_load` only."""

  def select_packs(packs: Sequence[RulePack], profile: StackProfile,
                   tracked_files: Sequence[str]) -> list[RulePack]:
      """Packs whose `detect.signals` are all in `profile.signals` and whose `detect.any_files`
      is empty or matches at least one tracked file. Sorted by name."""
  ```
- **Pack contents** (authored from the current file's language sections; generic rules only):
  `python` (signal `python`, `applies_to: ["**/*.py"]`, params `line_length`, `format_command`,
  `lint_command`, `test_command`), `cython` (signal `cython`), `rust-pyo3` (signals `rust`,
  `pyo3`), `svelte5-typescript` (signals `svelte5`, `typescript`).
  In pack YAML write the literal runes as `$$state`, `$$derived`, `$$props` and `$$effect`,
  and aliases as `$$lib` and `$$app` wherever they occur. Project notes use ordinary dollars.

### Module 5: Stack detection
- **Path**: `packages/ai-parrot/src/parrot/sdd/conventions/detect.py`
- **Responsibility**: a deterministic profile of the repository.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/conventions/detect.py  (new)
  class StackProfile(BaseModel):
      """Fields as in §2 Data Models. `signals` is sorted and unique."""

  def tracked_files(root: Path) -> list[str] | None:
      """`git ls-files` under `root` as posix paths, or None outside a git repository."""

  def detect_stack(root: Path, *, files: Sequence[str] | None = None) -> StackProfile:
      """Profile `root` without a model. `files` defaults to `tracked_files(root)`; when that is
      None only root-level configuration files are read. Never raises on an unreadable or
      malformed configuration file: the signal or param is simply absent.

      Signals:
        python      pyproject.toml, setup.py or setup.cfg at the root or in a tracked path
        cython      a tracked *.pyx or *.pxd
        rust        a tracked Cargo.toml
        pyo3        a Cargo.toml with a `pyo3` dependency, or build-backend `maturin`
        svelte5     a package.json whose (dev)dependencies pin svelte major 5
        typescript  a tracked tsconfig.json
        uv          uv.lock, or a [tool.uv] table
        pnpm        pnpm-lock.yaml

      Params:
        line_length     [tool.black] line-length, else ruff `line-length` (pyproject or ruff.toml)
        format_command  "black" when [tool.black] exists
        lint_command    "ruff check" when ruff is configured (pyproject or ruff.toml)
        test_command    `SddConfig.test_command` when set, else "pytest" when pytest is configured
        package_manager "uv" | "pnpm" | both joined by ", "

      source_roots / test_roots: `packages/*/src` and `packages/*/tests` for a uv workspace,
      else `src` and `tests` when tracked.
      """
  ```

### Module 6: Conventions render
- **Path**: `packages/ai-parrot/src/parrot/sdd/conventions/render.py`
- **Responsibility**: one text for every copy of the conventions file.
- **Depends on**: Modules 1, 4, 5
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/conventions/render.py  (new)
  MAX_CONVENTIONS_BYTES: int = 8_000
  GENERATED_MARKER: str = "<!-- generated by `parrot sdd install` — edit sdd/standing/notes/, not this file -->"
  SECTION_MARKER: str = '<!-- standing:section applies_to="{globs}" -->'

  class ConventionsTooLarge(ValueError):
      """The render exceeds MAX_CONVENTIONS_BYTES. Carries the size."""

  def render_conventions(project_notes: Sequence[StandingNote], packs: Sequence[RulePack],
                         profile: StackProfile) -> str:
      """Return the conventions file, or "" when there is no note at all.

      Layout: frontmatter `trigger: always_on`; GENERATED_MARKER; the title
      `# Codebase conventions` and one fixed binding sentence; one `## <section>` per project
      section (title = `note.section`, or the capitalized plural of `note.kind`), sorted by
      title; then one `## <pack.title>` per pack, sorted by name. Inside a section, notes are
      sorted by (kind, id) and render as `- <rule>`, the body indented by two spaces.
      A section whose notes all have a non-empty `applies_to` is preceded by SECTION_MARKER with
      the sorted union of their globs, comma-separated. Pack notes named by a project note's
      `overrides` are omitted. Pack text passes through `string.Template.safe_substitute` with
      the pack's `params` overlaid by `profile.params`. Substitute once in pack rules and bodies
      only. Escaped dollars render as one literal dollar. Omit retired notes and sections left
      empty by retirement or overrides. Return "" when no active rule remains. Pure; same
      inputs give byte-identical output.

      Raises:
          ConventionsTooLarge: the UTF-8 encoding is longer than MAX_CONVENTIONS_BYTES.
      """
  ```

### Module 7: Generation and ownership
- **Path**: `packages/ai-parrot/src/parrot/sdd/conventions/generate.py`;
  modifies `packages/ai-parrot/src/parrot/sdd/installer.py`, `packages/ai-parrot/src/parrot/sdd/cli.py`
- **Responsibility**: write the generated files, own them through the receipt, pre-fill the
  `sdd/CONVENTIONS.md` seed, extend the gap report.
- **Depends on**: Modules 2, 3, 6, 9, 10
- **Preflight and application** (same rules for normal install, dry-run and regeneration):
  1. Validate M10 paths before any installer writes. Compare normalized paths and resolved
     destinations against **all** manifest targets, including unselected hosts and seeds, the
     built-in rule paths, `sdd/standing` and its descendants, Git metadata and other extras.
     Reject collisions with `SddConfigError` naming the entry. Reject aliases through a parent
     directory as well. A symlink or path escaping the root can never be written or removed.
  2. Run `lint_store` on the full store, including parse failures, with **all** available pack
     note ids, M9's ADR resolver and M5's tracked files. Use the same checks as CLI lint.
     Report findings with code, note id or path, and message. Any error except `index-drift`
     raises `ValueError` during planning and exits the CLI nonzero before assets, seeds,
     projections or receipt change. Warnings are nonblocking. Never treat unreadable or
     invalid inputs as an empty store. Only after validation select active notes for rendering.
  3. Plan repair of a missing or stale `INDEX.md` from the validated notes. When the last note
     is retired or deleted, refresh an existing index to the header plus newline. A repository
     with no notes directory and no index needs no index or repair. A failed or oversized
     render must never trigger retirement or update the index, pre-fill or generation hashes.
  4. In the install loop handle conventions actions **before** `step.target in by_target`.
     They belong exclusively to the M7 apply helper. Never pass them to `_apply_asset`,
     which writes manifest bytes before its verb lookup. Share one private planning path
     between `plan_install` and `install_sdd_integration`. Keep the validated rendered bytes,
     expected target hashes and index content with the plan. Apply the validated plan once
     before saving the receipt. Dry-run prints the same actions without applying them.
     Recheck containment and ownership immediately before each mutation. Skip and warn if the
     destination changed since planning. A seed created by this install can be pre-filled
     if its bytes still equal the packaged seed. No flag bypasses validation or path protection.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/conventions/generate.py  (new)
  RULE_FILENAME: str = "codebase-conventions.md"

  class GeneratedOutcome(BaseModel):
      target: str
      action: Literal["generate", "skip-generated", "skip-empty", "skip-too-large",
                      "retire-generated", "refresh-index"]
      note: str = ""

  def conventions_targets(root: Path, hosts: Sequence[str]) -> list[str]:
      """`.agent/rules/codebase-conventions.md`; `.claude/rules/codebase-conventions.md` when
      "claude" is in `hosts`, then validated `load_sdd_config(root).conventions_extra_targets`.
      Raise SddConfigError before writes for reserved or duplicate destinations."""

  def plan_conventions(root: Path, hosts: Sequence[str], receipt: dict[str, Any], *,
                       regenerate: bool = False, user_packs: Path | None = USER_PACKS_DIR,
                       ) -> tuple[str, list[RulePack], list[GeneratedOutcome], list[str]]:
      """Detect, select, render and classify every target without writing. Returns the rendered
      text, the selected packs, one outcome per rule target, any refresh-index step and
      the warnings. Raise ValueError on blocking lint findings before classifying targets.

      For a valid non-empty render a target is `generate` when it is missing, when its sha256 equals
      `receipt["generated"][target]`, or when `regenerate` is true; otherwise `skip-generated`
      with a note saying whether it was edited or hand-written. For an empty render, a
      missing target is `skip-empty`, an unchanged owned target is `retire-generated`,
      and an edited or unrecorded target is `skip-generated` with a warning even under
      regeneration. `ConventionsTooLarge` gives `skip-too-large` and no projection writes.
      A symlink or outside-root target is always skipped unless already rejected as a
      collision. Apply the same path safety checks to the index and pre-fill."""

  def generate_conventions(root: Path, hosts: Sequence[str], receipt: dict[str, Any], *,
                           regenerate: bool = False, user_packs: Path | None = USER_PACKS_DIR,
                           ) -> list[str]:
      """Plan and apply for standalone calls. The installer uses the same private apply
      helper on its existing plan. Record sha256 under `receipt["generated"][target]` only
      after writing the target. For `retire-generated`, remove only the unchanged owned rule
      file and forget its hash after successful removal. Clear a stale hash for an already
      missing `skip-empty` target. Never remove notes, the index, seeds or unselected targets.
      Preserve hashes on edits and failed writes. Refresh the index as planned. Always derive
      the pre-fill from the packaged seed and track its hash separately in `generated`.
      Update `receipt["packs"]` ({name: {"version": int, "origin": "package" | "user"}})
      only after the selected rules are current, clearing it on successful retirement.
      The caller saves the receipt. Return one line per outcome and warning. Report per-target
      failures as `warning: <target> — <note>` without claiming success."""

  def prefill_seed(seed_text: str, profile: StackProfile) -> str:
      """Return the seed with one detected line added under "Package manager and environment"
      and "Format, lint and test commands". Returns `seed_text` unchanged when the profile has
      nothing for a heading. Applied only while the file on disk equals the packaged seed or the
      hash recorded for the previous pre-fill."""

  # packages/ai-parrot/src/parrot/sdd/installer.py  (modifies)
  # Extend PlanAction with all six GeneratedOutcome actions.          # verified: installer.py:150
  def _empty_receipt() -> dict[str, Any]: ...                        # verified: installer.py:285 — adds "generated": {}, "packs": {}
  def load_receipt(root: Path) -> dict[str, Any]: ...                # verified: installer.py:289 — keeps "generated" and "packs"
  def plan_install(root: Path, hosts: Sequence[str], *, keep_edits: bool = False, ...,
                   regenerate_conventions: bool = False) -> list[PlannedAction]: ...   # verified: installer.py:1139
  def install_sdd_integration(root: Path, hosts: Sequence[str] = ("claude",), *, ...,
                              regenerate_conventions: bool = False) -> list[str]: ...  # verified: installer.py:1846
  def project_conventions_gaps(root: Path) -> tuple[str, str] | None:                  # verified: installer.py:1730
      """Adds the cause "the detected stack differs from the generated conventions" when the
      receipt's `packs` differ from the packs selected now. Return shape unchanged."""

  # packages/ai-parrot/src/parrot/sdd/cli.py  (modifies)
  # `install` gains `--regenerate-conventions` (flag), passed through.                 # verified: cli.py:76
  ```

### Module 8: File scoping
- **Path**: modifies `packages/ai-parrot/src/parrot/flows/conventions.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`, and the four dispatchers
  `codex.py`, `llm.py`, `google_antigravity.py`, `google_coding.py` under
  `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/`
- **Responsibility**: drop the sections that apply to none of the task's files.
- **Depends on**: nothing in this spec (the marker format is fixed in §2).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/conventions.py  (modifies; stays stdlib-only)
  def load_project_conventions(
      cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES,
      files: Sequence[str] | None = None,
  ) -> str:                                                           # verified: conventions.py:61
      """As today, plus: marker lines are always removed from the returned text, and with a
      non-empty `files` every marked section whose globs match none of them is dropped. A
      section runs from its marker to the line before the next marker or `## ` heading at the
      same level. Unmarked sections are always kept. `files=None` or `[]` filters nothing."""

  def _glob_match(path: str, pattern: str) -> bool:
      """Posix glob: `**/` matches zero or more directories, `*` does not cross `/`."""

  def _scope_sections(text: str, files: Sequence[str]) -> str: ...

  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py  (modifies)
  def task_files_for_brief(brief: BaseModel, cwd: str) -> list[str]:
      """`parse_task_files` over `<cwd>/<brief.task_file>`.                # parse_task_files verified: fidelity.py:207
      Returns [] when `brief` has no `task_file`, `cwd` is empty, the path leaves `cwd`, or the
      file cannot be read."""

  # dispatchers — the call becomes, at each of the four sites:
  #   load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))
  # codex.py:652 · llm.py:1161 · google_antigravity.py:137 · google_coding.py:596
  # `task_files_for_brief` is imported inside the function, not at module level.
  ```

### Module 9: `wikitoolkit standing`
- **Path**: `packages/ai-parrot/src/parrot/memory/standing/cli.py`;
  modifies `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
- **Responsibility**: the two commands and the ADR resolver.
- **Depends on**: Modules 1, 2, 3, 4, 5
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/standing/cli.py  (new)
  @click.group(name="standing")
  def standing() -> None:
      """Standing notes: index and lint."""

  @standing.command("index")
  @click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
  @click.option("--check", is_flag=True)
  def index_cmd(path_: str, check: bool) -> None:
      """Write `sdd/standing/INDEX.md`. Validate source notes as in M7 before writing and refuse
      unsafe paths. With `--check`, write nothing and exit 1 on drift. A missing notes
      directory and missing index together are clean. A remaining index must reflect zero
      active notes after retirement or deletion."""

  @standing.command("lint")
  @click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
  @click.option("--json", "as_json", is_flag=True)
  def lint_cmd(path_: str, as_json: bool) -> None:
      """Run `lint_store` with the packs' note ids, the ADR resolver and the tracked files.
      Prints one `<severity> <code> <note_id>: <message>` line per finding. Exit 0 when the
      report is ok, 1 otherwise."""

  def adr_status_resolver(root: Path) -> Callable[[str], str | None]:
      """Map decision id → `source_status` by running `parse_adr` over the files matched by
      `DecisionConfig().adr_globs`. No wiki store is opened."""

  # packages/ai-parrot/src/parrot/knowledge/wiki/cli.py  (modifies; after the "standup" block)
  # wiki.add_command(LazyGroup(name="standing", import_path="parrot.memory.standing.cli",
  #                            attr="standing", help="Standing notes: index and lint."))   # verified: cli.py:2750
  ```

### Module 10: Extra targets setting
- **Path**: modifies `packages/ai-parrot/src/parrot/sdd/config.py`
- **Responsibility**: let a repository name more copies of the generated file.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/config.py  (modifies)
  class SddConfig(BaseModel):                                          # verified: config.py:102
      #: FEAT-1104 — more copies of the generated conventions file, repository-relative.
      conventions_extra_targets: list[str] = Field(default_factory=list)
      # Require normalized repository-relative POSIX .md paths. Reject absolute paths,
      # backslashes, empty, "." or ".." segments, duplicates, Git metadata, standing paths
      # and either built-in rule path. Raise as `skill_directories` does (config.py:38).
      # M7 checks the manifest and resolved aliases with the repository root available.
  ```

### Module 11: Protect `sdd/standing/`
- **Path**: modifies `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py`,
  `.claude/agents/sdd-coder.md`, `.agents/agents/sdd-coder/agent.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md`,
  `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md`
- **Responsibility**: enforce G9 at the file-tool, task declaration, staging and merge boundaries.
- **Depends on**: Module 12 (lands after the migration)
- **Interface Skeleton**:
  ```python
  # flows/dev_loop/protected_paths.py (stdlib-only)
  STANDING_PREFIX: str = "sdd/standing/"

  def refuse_protected_write(cwd: Path, path: Path) -> None:
      """Raise ValueError before mutation for standing paths or protected agent config.
      Check both the repository-relative path and its resolved destination, including
      aliases and the directory itself. Retain the current checks for agent config."""

  # flows/dev_loop/sdd_coder/fidelity.py (imports STANDING_PREFIX from protected_paths)
  PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/", STANDING_PREFIX)
  ```
  - Keep `protected_paths.py` independent of the engine. Use the same prefix when validating
    task packets in `acceptance_actions.py`. Reject the directory itself as well as descendants.
  - `write_file` and `edit_file` already call the guard. Validate all patch paths before
    `git apply`, including both rename/copy endpoints and quoted paths. Reject ambiguous paths.
    A rejected multi-file patch must leave every file untouched.
  - In `_commit_declared_changes` reject dirty standing paths before staging anything. Use
    `_dirty_paths` for both sides of moves. In `_consolidate_inner`, include protected SDD
    sources hidden by rename detection alongside protected agent paths in `moved_away`.
    Use NUL-delimited `--no-renames` output and fail closed on a failed diff. A native seat
    can change its own checkout outside the file tools. Reject that delivery before merge
    even if the destination alone is declared.

  Cardinal rule 6 of `sdd-coder.md` and the three later mentions of the prefix pair name
  `sdd/standing/` as well. The packaged twins are refreshed with
  `scripts/sdd/check_asset_sync.py --write`.

### Module 12: ai-parrot migration
- **Path**: `sdd/standing/notes/` (one `<id>.md` per note), `sdd/standing/INDEX.md`, `sdd/config.json`,
  `.agent/rules/codebase-conventions.md`, `.claude/rules/codebase-conventions.md`,
  `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md`, `ruff.toml` (comment),
  `sdd/.sdd-installed.json`, `packages/ai-parrot/tests/sdd/test_conventions_migration.py`,
  `packages/ai-parrot/tests/flows/test_conventions.py`
- **Responsibility**: move this repository onto the generator.
- **Depends on**: Modules 7, 8, 9
- **Content contract** (no code):
  - The sections "Stack", "Reuse first", "Repository layout" and "Tooling" become project notes
    with `section` set to today's heading. A line longer than 160 characters keeps its lead in
    `rule` and the rest in the body.
  - "Forbidden": the rows for `print`, `pip` / `poetry` / `requirements.txt` and `isort` /
    `prettier` become project notes. The three import rows are **not** migrated; `ruff.toml` and
    the TID251 gate enforce them. The `ruff.toml` comment at line 123, which says the substitutes
    are named in the conventions file, is reworded.
  - Lines of the "Python" and "TypeScript + Svelte" sections that name this repository's own
    paths, commands or policy become project notes with the same `section` title and an
    `applies_to`; the generic lines stay in the packs.
  - A note that restates an accepted ADR under `docs/decisions/` carries `source: adr:<id>`.
  - `sdd/config.json` gains `conventions_extra_targets` with the package copy path.
  - Generate all three copies in an isolated checkout with the Claude host selected,
    packaged packs only and `parrot sdd install --regenerate-conventions`. Keep unrelated
    installer changes out of the migration. Commit the three copies and the matching
    `sdd/.sdd-installed.json` entries together. Merge only the three `generated` hashes and
    the selected `packs` metadata into the existing receipt. Preserve all unrelated keys.
  - In a fresh checkout verify the three hashes against disk. Change one active project
    note, regenerate without the flag and check that all three copies and their hashes
    refresh together. A further unchanged install must be byte-identical.
  - Update `test_conventions_without_cwd_use_package_copy` for the generated title
    `# Codebase conventions` and a repository-specific fingerprint (e.g. `navigator-api`).
    Keep the missing-rule neutral fallback and three-way byte parity assertions.
  - `test_conventions_migration.py` holds one short fingerprint per bullet and table row of the
    pre-migration file, and a `RETIRED` list with the three import rows.

### Module 13: Documentation
- **Path**: `wiki/memory/standing-memory.md`, `wiki/sdd-tooling/sdd/generated-conventions.md`
- **Responsibility**: the two pages of §10.
- **Depends on**: Modules 7, 9

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_parse_note_valid` | M1 | frontmatter and body become a `StandingNote` |
| `test_parse_note_rejects_bad_id_long_rule_and_extra_key` | M1 | each raises `StandingNoteError` |
| `test_parse_note_rejects_unsafe_yaml` | M1 | a `!!python/object` tag does not execute and raises |
| `test_store_load_separates_valid_and_invalid` | M1 | bad files are returned as errors, good ones as notes |
| `test_store_read_rejects_traversal_id` | M1 | `read("../x")` returns None and opens no file |
| `test_store_missing_directory_is_empty` | M1 | no directory, no error |
| `test_render_index_sorted_and_stable` | M2 | sorted by (kind, id); two calls are byte-identical |
| `test_render_index_skips_retired_and_pack_notes` | M2 | neither appears |
| `test_lint_too_many_notes` | M3 | 61 active notes → `too-many-notes` error |
| `test_lint_index_over_budget` | M3 | index over 800 tokens → error, nothing truncated |
| `test_lint_near_duplicate_rules` | M3 | overlap ≥ 0.8 → error; below → none |
| `test_lint_override_missing` | M3 | `overrides` naming no pack note → error |
| `test_lint_adr_missing_and_not_accepted` | M3 | both codes; skipped without a resolver |
| `test_lint_index_drift` | M3 | hand-edited `INDEX.md` → error |
| `test_lint_stale_glob_is_warning` | M3 | report stays ok |
| `test_load_packs_ships_four_valid_packs` | M4 | the four packaged packs validate |
| `test_load_packs_user_pack_added_and_same_name_replaces` | M4 | new name added; same name replaces the packaged pack, with a warning and `origin == "user"` |
| `test_load_packs_invalid_user_pack_skipped` | M4 | bad YAML and bad schema give warnings, no raise; the packaged pack of that name stays |
| `test_pack_placeholder_without_default_fails` | M4 | `$x` with no param default fails validation |
| `test_pack_escaped_dollars` | M4, M6 | `$$state`, `$$derived`, `$$props`, `$$effect`, `$$lib` and `$$app` survive as single-dollar literals in rules and bodies alongside a real parameter. Project note dollars stay unchanged |
| `test_select_packs_by_signals_and_files` | M4 | all signals required; `any_files` needs one match |
| `test_detect_python_uv_workspace` | M5 | signals, `line_length` from `[tool.black]`, roots |
| `test_detect_ruff_toml_line_length_and_lint` | M5 | values read from a root `ruff.toml` |
| `test_detect_rust_with_and_without_pyo3` | M5 | `pyo3` only with the dependency or maturin |
| `test_detect_svelte_major_version` | M5 | svelte 5 sets `svelte5`; svelte 4 does not |
| `test_detect_ignores_untracked_files` | M5 | an ignored `*.pyx` does not set `cython` |
| `test_detect_malformed_config_is_tolerated` | M5 | broken TOML or JSON: no signal, no raise |
| `test_detect_outside_git` | M5 | root configuration only |
| `test_render_orders_sections_and_notes` | M6 | project sections by title, then packs by name |
| `test_render_marker_only_when_all_notes_scoped` | M6 | mixed section has no marker |
| `test_render_overrides_drop_pack_note` | M6 | the pack note is absent |
| `test_render_substitutes_params` | M6 | profile param wins over the pack default |
| `test_render_empty_is_empty_string` | M6 | no notes → "" |
| `test_render_too_large_raises` | M6 | over 8,000 bytes → `ConventionsTooLarge` |
| `test_generate_writes_missing_targets_and_records_hashes` | M7 | files, `generated` and `packs` in the receipt |
| `test_generate_refreshes_unedited_file` | M7 | recorded hash equals disk → rewritten |
| `test_generate_skips_edited_file_with_warning` | M7 | bytes unchanged; warning line |
| `test_generate_skips_hand_written_file_with_warning` | M7 | never recorded → untouched |
| `test_generate_regenerate_flag_overwrites` | M7 | both cases replaced |
| `test_generate_refuses_symlink_and_outside_root` | M7 | nothing written through either |
| `test_generate_nothing_detected_writes_nothing` | M7 | `skip-empty`; neutral block still served |
| `test_retire_preserves_unowned_and_edited_files` | M7 | empty render preserves edits, foreign targets, aliases and unselected targets even with regeneration |
| `test_invalid_or_oversized_is_not_empty` | M7 | failed validation or budget overflow cannot retire rules or advance generated hashes |
| `test_generation_rechecks_ownership` | M7 | a target changed after planning survives apply with a warning |
| `test_load_receipt_keeps_generated_and_packs` | M7 | round trip through `_save_receipt` |
| `test_gap_reports_stack_drift` | M7 | new pack detected after an install → third cause |
| `test_prefill_seed_only_while_unedited` | M7 | seed filled; edited file untouched; own pre-fill refreshed |
| `test_plan_install_lists_generated_steps` | M7 | `--dry-run` shows `generate` / `skip-generated` |
| `test_conventions_markers_always_stripped` | M8 | no marker in the output, with or without `files` |
| `test_conventions_files_drop_unmatched_sections` | M8 | a `.svelte` task loses the Cython section |
| `test_conventions_empty_files_filter_nothing` | M8 | `[]` and None are equal |
| `test_glob_match_double_star_and_single_star` | M8 | `**/*.py` matches `a.py` and `x/y/a.py`; `*.py` not `x/a.py` |
| `test_task_files_for_brief_failures_return_empty` | M8 | no `task_file`, empty `cwd`, traversal, unreadable |
| `test_standing_index_writes_and_checks` | M9 | writes; `--check` exits 1 on drift |
| `test_standing_lint_exit_codes_and_json` | M9 | 0 clean, 1 with an error finding |
| `test_standing_file_tools_refuse_mutation` | M11 | write, edit and multi-file patch fail before mutation for direct, aliased and renamed standing paths. An ordinary file remains writable |
| `test_standing_task_packet_refused` | M11 | reject lexical and resolved protected paths even when declared |
| `test_conventions_without_cwd_use_package_copy` | M12 | generated title and ai-parrot fingerprint, no section markers |
| `test_migration_keeps_every_rule` | M12 | every fingerprint of the pre-migration file is in the regenerated file, or in `RETIRED` |
| `test_adr_status_resolver_reads_decision_files` | M9 | accepted and proposed ADR fixtures |
| `parrot sdd techwiki check --spec sdd/specs/memory-design-standing.spec.md` | M13 | verify both required documentation pages with the existing checker |

### Integration Tests

| Test | Description |
|---|---|
| `test_install_generates_conventions_in_python_repo` | `parrot sdd install` in a fresh Python repository writes the rule file with the `python` pack |
| `test_install_generates_for_svelte_only_repo` | only the Svelte pack; no Python section |
| `test_install_is_idempotent` | two installs give byte-identical files and receipt |
| `test_install_claude_host_writes_identical_twin` | `.claude/rules/` equals `.agent/rules/` |
| `test_codex_prompt_scopes_conventions_by_task_files` | the codex prompt for a Svelte task has no Cython section |
| `test_repository_store_lints_clean` | this repository's `sdd/standing/` passes `lint_store` with no error |
| `test_extra_targets_reject_absolute_and_parent` | `conventions_extra_targets` rejects an absolute path and a parent segment |
| `test_extra_targets_reject_reserved_paths` | loading the repository config rejects duplicates, non-normalized paths, built-in copies, Git metadata and standing paths |
| `test_install_rejects_target_collisions_before_writes` | edited `sdd/CONVENTIONS.md`, `sdd/WORKFLOW.md`, an unselected host asset and resolved aliases fail before writes in dry-run, normal and forced regeneration. No generated action reaches `_apply_asset` |
| `test_install_lints_before_writing` | invalid YAML, both caps, near-duplicate, unknown override or missing/unaccepted ADR fail with diagnostics and byte-identical assets, rules, index, seed and receipt. Repeat with dry-run and regeneration |
| `test_install_repairs_only_index_drift` | missing or stale index and stale-glob warning permit valid generation. Dry-run only previews repair. CLI lint reports drift until repaired |
| `test_install_retires_last_rule` | retire or delete the only note without a selected pack. Preview, apply, verify neutral prompt, header-only index and removed hashes, then reinstall idempotently |
| `test_standing_protected_through_delivery` | declared standing edits never stage. Committed renames into or out of standing fail consolidation, including a declared destination and an undeclared source |
| `test_migration_refreshes_from_clean_checkout` | committed receipt matches all three copies. A note change refreshes them without force and preserves unrelated receipt data |
| `test_standing_note_is_wiki_relevant` | `is_wiki_relevant("sdd/standing/notes/x.md", ...)` is true |

### Validation Contract

tests:
- packages/ai-parrot/tests/memory/standing/test_store.py
- packages/ai-parrot/tests/memory/standing/test_render.py
- packages/ai-parrot/tests/memory/standing/test_lint.py
- packages/ai-parrot/tests/memory/standing/test_cli.py
- packages/ai-parrot/tests/sdd/test_conventions_packs.py
- packages/ai-parrot/tests/sdd/test_conventions_detect.py
- packages/ai-parrot/tests/sdd/test_conventions_render.py
- packages/ai-parrot/tests/sdd/test_conventions_generate.py
- packages/ai-parrot/tests/sdd/test_conventions_migration.py
- packages/ai-parrot/tests/sdd/test_installer.py
- packages/ai-parrot/tests/sdd/test_config.py
- packages/ai-parrot/tests/sdd/test_acceptance_actions.py
- packages/ai-parrot/tests/self_/test_doctor_sdd.py
- packages/ai-parrot/tests/flows/test_conventions.py
- packages/ai-parrot/tests/flows/dev_loop/test_rules_parity.py
- packages/ai-parrot/tests/flows/dev_loop/test_prompt_builders_conventions.py
- packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checkpoint.py
- tests/sdd_scripts/test_check_asset_sync.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def git_repo(tmp_path):
    """An initialized git repository with helpers to add and track files."""

@pytest.fixture
def standing_root(tmp_path):
    """`<tmp>/sdd/standing` with a `notes/` directory and a note writer."""

@pytest.fixture
def user_packs(tmp_path):
    """A directory passed as `user_dir` / `user_packs`; the real home is never read in tests."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** A note file with valid frontmatter loads as a `StandingNote`; a file with an invalid id, a rule longer than 160 characters, an unknown key or unsafe YAML is reported as an error and never loaded.
- [ ] **AC2** `StandingStore.read` returns None for an id that does not match the id pattern, without opening a file.
- [ ] **AC3** `render_index` returns one `- [id] rule` line per active project note, sorted by kind then id, and two calls on the same notes are byte-identical.
- [ ] **AC4** A store with more than 60 active notes, or an index over 800 tokens, fails lint; no note is dropped or truncated to make it pass.
- [ ] **AC5** Lint fails on a duplicate id, two near-duplicate rules, an `overrides` target that no pack defines, an `INDEX.md` that differs from the render, and an ADR pointer whose decision is missing or not accepted.
- [ ] **AC6** A glob that matches no tracked file is a warning and does not fail lint.
- [ ] **AC7** The package ships the packs `python`, `cython`, `rust-pyo3` and `svelte5-typescript`, and each validates.
- [ ] **AC8** A valid pack in the user directory is loaded, and one with a packaged name replaces the packaged pack with a warning; a user pack with invalid YAML or an invalid schema is skipped with a warning, replaces nothing, and the install continues.
- [ ] **AC9** `detect_stack` sets `python`, `cython`, `rust`, `pyo3`, `svelte5`, `typescript`, `uv` and `pnpm` from tracked files and configuration only; a file ignored by git sets nothing.
- [ ] **AC10** The line length and the lint, format and test commands in the profile come from the repository's configuration (`pyproject.toml`, `ruff.toml`, `sdd/config.json`), and a malformed configuration file raises nothing.
- [ ] **AC11** `render_conventions` gives byte-identical output for the same inputs, with project sections before pack sections.
- [ ] **AC12** A section whose notes all declare `applies_to` is preceded by one marker line carrying their globs; any other section has none.
- [ ] **AC13** A render longer than 8,000 bytes is refused and no target is written.
- [ ] **AC14** On a fresh install with a valid non-empty render, `parrot sdd install` writes `.agent/rules/codebase-conventions.md`, and `.claude/rules/codebase-conventions.md` with identical bytes when the `claude` host is selected.
- [ ] **AC15** A generated file whose bytes differ from the hash in the receipt is left unchanged and the install prints a warning naming it.
- [ ] **AC16** A conventions file the installer never recorded is left unchanged and the install prints a warning naming it.
- [ ] **AC17** `--regenerate-conventions` replaces an edited or hand-written conventions file only with a valid non-empty render at a safe target.
- [ ] **AC18** Two consecutive installs on an unchanged repository leave the generated files and the receipt byte-identical.
- [ ] **AC19** After a new stack appears in the repository, `project_conventions_gaps` reports that the detected stack differs from the generated conventions.
- [ ] **AC20** `load_project_conventions` never returns a marker line.
- [ ] **AC21** With `files` set, a marked section whose globs match none of the files is absent from the result, and every unmarked section is present.
- [ ] **AC22** The codex, llm, google_coding and google_antigravity prompts for a task carry only the sections that apply to the files listed in its task file; with no readable task file they carry every section.
- [ ] **AC23** `wikitoolkit standing index` refreshes `sdd/standing/INDEX.md` from valid sources. With `--check` it writes nothing and exits 1 on drift. With neither notes directory nor index, it exits 0 without creating files.
- [ ] **AC24** `wikitoolkit standing lint` exits 0 on a clean store and 1 when a finding is an error.
- [ ] **AC25** A tracked note under `sdd/standing/notes/` is wiki-relevant, so `wikitoolkit build` ingests it.
- [ ] **AC26** `conventions_extra_targets` accepts distinct, normalized repository-relative `.md` paths outside reserved locations and rejects absolute paths and parent segments.
- [ ] **AC27** `is_protected_sdd_path("sdd/standing/notes/x.md")` is true, and cardinal rule 6 of `sdd-coder.md` and its three twins names `sdd/standing/`.
- [ ] **AC28** In this repository the three copies of `codebase-conventions.md` are generated, byte-identical and at most 8,000 bytes.
- [ ] **AC29** Every bullet and table row of the pre-migration conventions file is present in the regenerated file, except the three import rows of "Forbidden", which are listed as retired.
- [ ] **AC30** This repository's `sdd/standing/` passes lint with no error.
- [ ] **AC31** `sdd/CONVENTIONS.md` is pre-filled only while it equals the packaged seed or the installer's previous pre-fill.
- [ ] **AC32** `parrot sdd techwiki check` passes with the two pages of §10.
- [ ] **AC33** Every test file in the Validation Contract passes.
- [ ] **AC34** `load_project_conventions(cwd)` and `load_project_conventions(None)` called without `files` keep their signature and return every section, and `install_sdd_integration` called without the new argument keeps the `keep_edits` behaviour for packaged assets.
- [ ] **AC35** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC36** Install and dry-run reject reserved or duplicate destinations, including manifest seeds and resolved aliases, before any write, even with regeneration. No conventions action reaches `_apply_asset`.
- [ ] **AC37** Install and dry-run report all source lint errors and exit nonzero without changing files or receipt. Index drift alone is repairable, warnings are nonblocking, and dry-run never repairs anything.
- [ ] **AC38** After the last rule disappears, install retires only unchanged, owned, selected rules, clears their hashes and refreshes any existing index to header-only. Edited and foreign targets survive. With no remaining repository rule the loader serves the neutral block.
- [ ] **AC39** Coder write, edit and patch tools reject direct and aliased standing paths before mutation. Task packets, staging and consolidation reject protected changes, including both sides of renames, even when declared.
- [ ] **AC40** The tracked receipt matches all three migrated copies and records the selected packs. In a fresh checkout a changed note refreshes all copies and hashes without regeneration flags and preserves unrelated receipt entries.
- [ ] **AC41** Pack rules and bodies render escaped Svelte runes and aliases with one dollar sign, substitute real parameters exactly once and leave project notes untouched.
- [ ] **AC42** The package fallback includes `# Codebase conventions` and an ai-parrot-specific rule. A checkout without a local rule still receives the neutral block.

---

## 6. Codebase Contract

> `P/` = `packages/ai-parrot/src/parrot/`, `T/` = `packages/ai-parrot/tests/`.

### Verified Imports

```python
from parrot.flows.conventions import CODER_RULE_NAMES, RULES_DIRNAME, CONVENTIONS_PREAMBLE, load_project_conventions
#   verified: P/flows/conventions.py:98 (__all__ has exactly these four)
from parrot.sdd.installer import (
    install_sdd_integration, plan_install, classify_entry, load_receipt, load_manifest,
    project_conventions_gaps, PlannedAction, RECEIPT_PATH, RECEIPT_SCHEMA_VERSION, SUPPORTED_HOSTS,
)   # verified: P/sdd/installer.py (module-level names)
from parrot.sdd.config import SddConfig, load_sdd_config                 # verified: P/sdd/config.py:102, :361
from parrot.flows.dev_loop.sdd_coder.fidelity import PROTECTED_SDD_PREFIXES, is_protected_sdd_path, parse_task_files
#   verified: P/flows/dev_loop/sdd_coder/fidelity.py:24, :28, :207
from parrot.knowledge.wiki.lazy_commands import LazyGroup                # verified: P/knowledge/wiki/cli.py:2742
from parrot.knowledge.wiki.decisions.parser import parse_adr             # verified: P/knowledge/wiki/decisions/parser.py:252
from parrot.knowledge.wiki.decisions.models import DecisionRecord, DecisionConfig   # verified: models.py:224, :88
from parrot.knowledge.wiki.repo_scan import discover_repo_files, is_wiki_relevant   # verified: repo_scan.py:369, :216
import yaml                                                              # PyYAML>=6.0.2 — packages/ai-parrot/pyproject.toml:58
```

### Existing Class Signatures

```python
# P/flows/conventions.py  (98 lines, stdlib-only leaf: "must never import parrot.flows.dev_loop", :1-6)
CODER_RULE_NAMES: tuple[str, ...] = ("codebase-conventions",)            # :17
RULES_DIRNAME: str = ".agent/rules"                                      # :18
CONVENTIONS_PREAMBLE: str                                                # :19-21
_SEPARATOR: str = "\n\n---\n\n"                                          # :22
_NEUTRAL_RULE: str                                                       # :23-27
def _strip_frontmatter(text: str) -> str:                                # :31-53
def _package_rule(name: str) -> str:                                     # :56-58  files("parrot.flows") / "_rules_data" / f"{name}.md"
def load_project_conventions(cwd: str | os.PathLike[str] | None = None, *,
                             names: Sequence[str] = CODER_RULE_NAMES) -> str:   # :61-95
    # ValueError for an unknown name (:80-81); <cwd>/.agent/rules/<name>.md when it is a file (:83-86);
    # cwd None -> package copy (:88-89); file missing -> WARNING + _NEUTRAL_RULE (:90-93);
    # block = f"## Project rule: {name}\n\n{_strip_frontmatter(text).strip()}" (:94)

# P/sdd/installer.py
SUPPORTED_HOSTS: tuple[str, ...] = ("claude", "codex", "google")         # :42
RECEIPT_PATH = Path("sdd/.sdd-installed.json")                           # :47
RECEIPT_SCHEMA_VERSION = 1                                               # :48
FileState = Literal["missing", "current", "outdated", "edited", "foreign"]   # :143
PlanAction = Literal["write", "upgrade", "overwrite", "skip-current", ...]   # :150-189 (closed Literal)
class PlannedAction(BaseModel):                                          # :192-200
    action: PlanAction; target: str; note: str = ""
def _sha256(data: bytes) -> str:                                         # :281
def _empty_receipt() -> dict[str, Any]:                                  # :285
def load_receipt(root: Path) -> dict[str, Any]:                          # :289-326  rebuilds from KNOWN keys; an unknown key is dropped
def _save_receipt(root: Path, receipt: dict[str, Any]) -> None:          # :336-342
def _under(path: Path, base: Path) -> bool:                              # :350
def classify_entry(root: Path, entry: dict[str, Any], receipt: dict[str, Any], hook: str = GUARD_HOOK_LINE) -> FileState:   # :1115-1136
def plan_install(root: Path, hosts: Sequence[str], *, keep_edits: bool = False, hook: str = GUARD_HOOK_LINE,
                 base_branch: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True,
                 agy_permissions: bool = True) -> list[PlannedAction]:   # :1139-1197
def _git_out(root: Path, *args: str) -> str:                             # :1225
def _apply_asset(root, entry, action: PlannedAction, receipt, hook=GUARD_HOOK_LINE) -> str:   # :1410-1440 (symlink refusal :1424)
_PYTHON_PROJECT_FILES: tuple[str, ...] = ("pyproject.toml", "setup.py", "setup.cfg")   # :1612
def _read_pyproject(root: Path) -> dict[str, Any]:                       # :1615-1624
def project_conventions_gaps(root: Path) -> tuple[str, str] | None:      # :1730-1764  causes joined by " and "
def install_sdd_integration(root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False,
    dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False,
    hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True,
    agy_permissions: bool = True) -> list[str]:                          # :1846-1979
    # :1931 receipt = load_receipt(root); :1934-1960 dispatch loop; :1961 _save_receipt(root, receipt);
    # :1966-1967 gap note

# P/sdd/cli.py
# _keep_edits_option :24-31; @sdd.command() def install(path_, hosts, keep_edits, force, portable, ...) :76-134;
# call into install_sdd_integration :141-150

# P/sdd/config.py
class SddConfig(BaseModel):                                              # :102  model_config = ConfigDict(extra="forbid") :105
def load_sdd_config(root: Path | None = None) -> SddConfig:              # :361

# P/flows/dev_loop/models/base.py
class TaskScopedBrief(BaseModel):                                        # :490-521
    task_file: str = ""                                                  # :511  repo-relative path, may be empty

# P/flows/dev_loop/sdd_coder/fidelity.py
PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")  # :24
def is_protected_sdd_path(path: str) -> bool:                            # :28-30
def parse_task_files(task_md: str) -> List[str]:                         # :207

# P/knowledge/wiki/decisions
def parse_adr(rel_path: str, text: str, known_prefixes: frozenset[str] | None = None
              ) -> tuple[DecisionRecord | None, list[DecisionDiagnostic]]:   # parser.py:252
class DecisionRecord:  decision_id: str  # models.py:228;  source_status: Literal[..., "accepted", ...]  # :234
class DecisionConfig:  adr_globs: list[str]  # models.py:92-94, default includes "docs/decisions/**/*.md"

# P/knowledge/wiki/repo_scan.py
def is_wiki_relevant(rel_path, suffixes, exclude_dirs) -> bool:          # :216
def discover_repo_files(root, suffixes=None, exclude_dirs=None, use_git=True) -> list[str]:   # :369
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| M7 apply helper | `install_sdd_integration` | consume validated plan before `_save_receipt(root, receipt)` | `P/sdd/installer.py:1961` |
| `lint_store` and M9 resolver | M7 preflight | abort on invalid sources before the dispatch loop | `P/sdd/installer.py:1919` |
| `GeneratedOutcome` | install loop | separate conventions actions before manifest lookup | `P/sdd/installer.py:1935` |
| `STANDING_PREFIX` | file tools and engine | guard mutations and check protected rename sources | `P/flows/dev_loop/protected_paths.py:27`, `P/flows/dev_loop/sdd_coder/engine.py:5370` |
| `plan_conventions` | `plan_install` | appended steps | `P/sdd/installer.py:1174` |
| stack-drift cause | `project_conventions_gaps` | one more entry in `causes` | `P/sdd/installer.py:1730` |
| `files=` | `_build_codex_prompt` | keyword argument | `P/flows/dev_loop/dispatchers/codex.py:652` |
| `files=` | `_initial_messages` (llm) | keyword argument | `P/flows/dev_loop/dispatchers/llm.py:1161` |
| `files=` | `_initial_messages` (antigravity) | keyword argument | `P/flows/dev_loop/dispatchers/google_antigravity.py:137` |
| `files=` | `_build_agy_prompt` | keyword argument | `P/flows/dev_loop/dispatchers/google_coding.py:596` |
| `standing` group | `wiki` click group | `wiki.add_command(LazyGroup(...))` | `P/knowledge/wiki/cli.py:2750` |
| `adr_status_resolver` | `parse_adr` | function call per ADR file | `P/knowledge/wiki/decisions/parser.py:252` |

In the four dispatchers `brief` is typed `BaseModel`, not `TaskScopedBrief`; read `task_file` with
`getattr(brief, "task_file", "")`. The task markdown is not in scope there, only `brief` and `cwd`.

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.memory.standing`~~ — `P/memory/` holds agent_memory, compaction, dream, dynamics, episodic, skills, unified, user.
- ~~`parrot.sdd.conventions`~~, ~~`detect_stack`~~, ~~`StackProfile`~~, ~~`render_conventions`~~, ~~`RulePack`~~ — no file matches.
- ~~`render_index`~~, ~~`StandingLintReport`~~, ~~`StandingStore`~~ — no file matches.
- ~~`sdd/standing/`~~ — the repository has no such directory.
- ~~a `files` parameter on `load_project_conventions`~~ and ~~section markers~~.
- ~~a manifest entry for `codebase-conventions.md`~~ — a test asserts there is none; do not add one.
- ~~a "generated" `FileState`~~, ~~`generate` / `skip-generated` plan actions~~, ~~receipt keys `generated` / `packs`~~.
- ~~`SddConfig.conventions_extra_targets`~~.
- ~~`STANDING_PREFIX`~~ — the write guard covers agent configuration only. The engine's rename-source check also only covers agent configuration.
- ~~a `standing` group in `wikitoolkit`~~.
- ~~`wiki/memory/standing-memory.md`~~, ~~`wiki/sdd-tooling/sdd/generated-conventions.md`~~.
- ~~`pathlib.PurePath.full_match`~~ — Python 3.13 only; the floor is 3.11.5 (`packages/ai-parrot/pyproject.toml:18`).
- ~~a frontmatter parser that returns a mapping in `P/sdd` or `P/flows`~~ — only `_strip_frontmatter` and two helpers that return the raw block.
- ~~`StandingProposal`~~, ~~`StandingStore.propose`~~, ~~`build_standing_layer`~~ — Spec 2; not in this feature.
- ~~non-Python detection in `installer.py`~~ — nothing there reads `Cargo.toml`, `package.json` or `*.pyx`.

### Edit Sites (Blueprint Anchors)

Review additions verified against `dc6974173c`. Original anchors were recorded at `03f40cfe5f`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/standing/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/memory/standing/models.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/memory/standing/store.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/memory/standing/render.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/memory/standing/lint.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/memory/standing/cli.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/python.yaml` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/cython.yaml` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/rust-pyo3.yaml` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/packs/svelte5-typescript.yaml` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/detect.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/render.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/sdd/conventions/generate.py` | CREATE | — | — | — |
| `packages/ai-parrot/pyproject.toml` | MODIFY | `"parrot.sdd" = [` | `pyproject.toml:1036` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `PlanAction = Literal[` | `installer.py:150` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def _empty_receipt() -> dict[str, Any]:` | `installer.py:285` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def load_receipt(root: Path) -> dict[str, Any]:` | `installer.py:289` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def plan_install(` | `installer.py:1139` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    plan.append(PlannedAction(action="gitignore", target=".gitignore"))` | `installer.py:1174` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def project_conventions_gaps(root: Path) -> tuple[str, str] \| None:` | `installer.py:1730` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `def install_sdd_integration(` | `installer.py:1846` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    plan = plan_install(` | `installer.py:1919` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `        if step.target in by_target:` | `installer.py:1935` | 1 |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `    _save_receipt(root, receipt)` followed by `    actions.append(f"{RECEIPT_PATH} — written; commit it with the installed files` | `installer.py:1961` | 3 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `@_keep_edits_option` followed by `@click.option("--force",` | `cli.py:79` | 2 |
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `class SddConfig(BaseModel):` | `config.py:102` | 1 |
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | `def load_project_conventions(` | `conventions.py:61` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")` | `fidelity.py:24` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `def parse_task_files(task_md: str) -> List[str]:` | `fidelity.py:207` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py` | MODIFY | `def refuse_protected_write(cwd: Path, path: Path) -> None:` | `protected_paths.py:27` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` | MODIFY | `    def _validate_patch_paths(self, cwd: str, patch: str) -> None:` | `llm.py:2254` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `    def _dirty_paths(porcelain_z: str) -> List[str]:` (reuse for the staging check below) | `engine.py:4786` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        dirty = self._dirty_paths(status)` followed by `declared = {p for p in expected if not is_protected_sdd_path(p) and not is_protected_agent_config(p)}` in `_commit_declared_changes` | `engine.py:4944` | 2 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        moved_away = [p for p in sides.splitlines() if is_protected_agent_config(p) and p not in changed]` | `engine.py:5370` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` | MODIFY | `            if is_protected_agent_config(candidate) or candidate.startswith((".git/", "sdd/tasks/", "sdd/ledger/")):` | `acceptance_actions.py:327` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex.py` | MODIFY | `        conventions = load_project_conventions(cwd or None)` | `codex.py:652` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` | MODIFY | `load_project_conventions(cwd or None)` | `llm.py:1161` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY | `load_project_conventions(cwd or None)` | `google_antigravity.py:137` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | MODIFY | `        conventions = load_project_conventions(cwd or None)` | `google_coding.py:596` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `wiki.add_command(` inside the `LazyGroup(name="standup",` block | `cli.py:2750` | 7 |
| `.claude/agents/sdd-coder.md` | MODIFY | ``6. **YOU NEVER TOUCH `sdd/tasks/` OR `sdd/ledger/`.**`` | `sdd-coder.md:77` | 1 |
| `.agents/agents/sdd-coder/agent.md` | MODIFY | same rule-6 line | `agent.md:49` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | regenerated by `check_asset_sync.py --write` | — | — |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` | MODIFY | regenerated by `check_asset_sync.py --write` | — | — |
| `.agent/rules/codebase-conventions.md` | MODIFY | whole file, regenerated | `codebase-conventions.md:1` | — |
| `.claude/rules/codebase-conventions.md` | MODIFY | whole file, regenerated | `codebase-conventions.md:1` | — |
| `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md` | MODIFY | whole file, regenerated | `codebase-conventions.md:1` | — |
| `ruff.toml` | MODIFY | `[lint.flake8-tidy-imports.banned-api]` (the comment two lines above it) | `ruff.toml:125` | 1 |
| `sdd/config.json` | MODIFY | `"fix_max_workers": 5,` | `config.json:17` | 1 |
| `sdd/.sdd-installed.json` | MODIFY | `  "schema_version": 1,` (retain schema, add generated hashes and packs) | `.sdd-installed.json:100` | 1 |
| `packages/ai-parrot/tests/flows/test_conventions.py` | MODIFY | `    assert "AI-Parrot codebase conventions" in load_project_conventions(None)` | `test_conventions.py:45` | 1 |
| `sdd/standing/notes/` (one file per note) | CREATE | — | — | — |
| `sdd/standing/INDEX.md` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_conventions_migration.py` | CREATE | — | — | — |
| `wiki/memory/standing-memory.md` | CREATE | — | — | — |
| `wiki/sdd-tooling/sdd/generated-conventions.md` | CREATE | — | — | — |

- `.claude/agents/sdd-coder.md` repeats the prefix pair at lines 200, 224 and 239; those three
  mentions change with rule 6.
- The §4 Validation Contract includes all test files in scope. M11 extends the existing
  `test_fidelity.py`, `test_llm_code_dispatcher.py`, `test_engine_plan_merge.py` and
  `test_acceptance_actions.py` suites for AC27 and AC39.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- `P/flows/conventions.py` stays a stdlib-only leaf. It imports nothing from `parrot.memory`,
  `parrot.sdd` or `parrot.flows.dev_loop`; the marker format is its only link to the generator.
- The standing store, models, render and lint use only Pydantic, PyYAML and the standard library.
  Only the lazy CLI module imports `click` for decorators. Import wiki and pack helpers inside
  functions. The resolver can be called without opening a wiki store or importing the installer.
  `parrot/memory/__init__.py` resolves names lazily, so importing the subpackage stays light.
- New installer logic lives in `parrot/sdd/conventions/`; `installer.py` gains call sites only.
- Refuse a symlinked target or one resolving outside the repository root, as `_apply_asset` does
  (`installer.py:1424`).
- Pydantic v2 models with `extra="forbid"`; Google-style docstrings; `logging.getLogger(__name__)`.
- Warnings follow the installer's existing form, `warning: <target> — <note>`.
- After any change under `.claude/`, `.agents/` or `.agent/` that has a packaged twin, run
  `scripts/sdd/check_asset_sync.py --write`.

### Known Risks / Gotchas

- **`installer.py` is the most contended file in the repository** (30 commits in eight weeks).
  Recheck the M7 planning, dispatch and receipt anchors before editing.
- **Tests that pin today's behaviour.** `test_install_prints_project_conventions_note`
  (`T/sdd/test_installer.py:1159`) and the three `test_project_conventions_gaps_*` tests assert
  "report, do not write". In an empty repository nothing is detected, so they should still pass;
  any that sets up a Python project needs its expectation updated in the M7 task.
- **Three-way parity and the byte budget.** `T/flows/dev_loop/test_rules_parity.py` requires the
  three copies to be byte-identical and the package copy to stay at or under 8,000 bytes (6,998
  today). Marker lines add bytes and the retired import rows remove some. If the regenerated file
  is over budget, the owner retires or shortens notes; the budget is not raised.
- **The migration is not mechanical.** Tables become bullets, and section order becomes
  alphabetical. The fingerprint test proves no rule was lost; the owner reviews the diff.
- **The index cap may bite on day one.** About 28 project notes at up to 160 characters each is
  close to 800 tokens. Lint failing here is the intended outcome, resolved by merging notes.
- **Checkpoint drift.** `checkpoint.py` hashes the conventions copies. The migration task
  regenerates them alone before M11. A feature already in flight on another branch sees
  drift when it rebases.
- **User packs make output machine-dependent.** Two operators with different
  `~/.parrot/rules/packs/` generate different files, and a user pack can replace a shipped pack
  entirely, so even the base rules may differ between machines. The receipt records each pack's origin, and
  the stack-drift cause of the gap report fires when the recorded packs differ. Tests never read
  the real home directory.
- **Claude seats are not scoped.** They read `.claude/rules/` whole. Marker lines are HTML
  comments and are visible to them; that is harmless.
- **Import cycle.** The dispatchers do not import `sdd_coder` today. `task_files_for_brief` is
  imported inside the function at each call site.
- **Protection order.** M11 must merge after M12; otherwise the migration task cannot write or
  stage its notes.
- **Protected agent files.** A sandboxed worker cannot edit `.claude/agents/sdd-coder.md` or its
  twins. The M11 prose edit is applied from the host.
- **`sidemantic`** is banned in `ruff.toml` but has no row in today's "Forbidden" table. Nothing
  to migrate; the retirement of the import rows makes the mismatch disappear.
- **Public notes.** `sdd/standing/notes/` is tracked in a public repository: no customer names,
  email addresses or data rows in a note body.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `PyYAML` | `>=6.0.2` (already declared, `packages/ai-parrot/pyproject.toml:58`) | note frontmatter and pack files |
| `click` | already declared | the `standing` command group |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | tokens estimated as `len(text) // 4` | off by a constant factor from a real tokenizer | the cap must track a specific model's tokenizer |
| M3 | near-duplicate check is word-set overlap | misses paraphrases, may flag two short rules sharing most words | false positives or missed duplicates are reported |
| M6 | scoping is per section, not per note | one unscoped note keeps its whole section for every task | Spec 2 delivers per-note scoping through the brief |

---

## Decisions

```yaml
schema_version: 1
document_id: memory-design-standing
entries:
  - id: conventions-ownership
    statement: The installer must validate standing sources and reserve manifest destinations before writing, and may retire only unchanged rule files whose hashes match the receipt.
    relation: constrains
    about: [memory, config]
    targets: [file:packages/ai-parrot/src/parrot/sdd/installer.py, file:packages/ai-parrot/src/parrot/sdd/config.py]
    rationale: A generated action routed to the asset writer can overwrite a team seed, and an invalid source must never look like retirement.
  - id: standing-write-protection
    statement: Coder file tools must refuse standing mutations before writing and the engine must reject protected changes on either side of a rename.
    relation: requires
    about: [flows, memory]
    targets: [file:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py, file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py]
    rationale: A final path check alone misses local mutations and the deleted source of a move.
```

## Consequences

<!-- decision-audit: input_digest=sha256:1c40a34afc6a39044aa598240a2ae66bb6cb2fba6210319ac1ddf76a59379e8a evaluation_digest=sha256:97932add4702ac7275e348011edd73fda91ec53bca69099da8f965957cc7456b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: conventions, sdd-coder, sdd-installer, standing-memory
- Targets resolved: 4/4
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
      "skills",
      "tools"
    ],
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "conventions",
      "sdd-coder",
      "sdd-installer",
      "standing-memory"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:97932add4702ac7275e348011edd73fda91ec53bca69099da8f965957cc7456b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:1c40a34afc6a39044aa598240a2ae66bb6cb2fba6210319ac1ddf76a59379e8a",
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
    "structural_revision": "sha256:e492d5915bdbfdc01bf8e8e8f6694dc2bc1d85bed5ecb88387941f6169952809",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **How do standing notes reach coder seats?** — *Resolved in proposal*: hybrid. Packs and project notes travel in the generated conventions file (this spec). Learned notes and task-file scoping for Claude seats travel in a `standing_memory` brief field (Spec 2).
- [x] **One feature or two?** — *Resolved in proposal*: two specs. This one is the store and the generator.
- [x] **Where do pending proposals live?** — *Resolved in proposal*: only the engine writes them. Not in this spec.
- [x] **How do notes relate to accepted ADRs?** — *Resolved in proposal*: a note points at its ADR with `source: adr:<id>`; lint fails when the decision is missing or not accepted (M3, AC5).
- [x] **Where does the standing layer render?** — *Resolved in proposal*: priority 13. Not in this spec.
- [x] **What happens to the import rows of "Forbidden"?** — *Resolved in proposal*: retired from the prompt (M12, AC29).
- [x] **Are approved notes projected into the wiki plane?** — *Resolved in proposal*: yes, read-only. Tracked notes are already ingested as `document` pages (AC25).
- [x] **How does a coder return note proposals?** — *Resolved in proposal*: a separate field. Not in this spec.
- [x] **Does the installer import a repository's existing rules?** — *Resolved in proposal*: no; `wikitoolkit standing import` in Spec 2. Here a hand-written file is skipped with a warning (AC16).
- [x] **Where do packs live?** — *Resolved in proposal*: in the package, plus `~/.parrot/rules/packs/` (M4, AC8).
- [x] **Unattended runs?** — *Resolved in proposal*: proposals accumulate. Not in this spec.
- [x] **Can the package copy be retired?** — *Resolved in proposal*: no. It is listed in `conventions_extra_targets` and generated with the others (M10, M12).
- [x] **Is there a parity test today?** — *Resolved by evidence*: yes, `T/flows/dev_loop/test_rules_parity.py` is tracked and pins three-way byte parity and the 8,000-byte budget. The proposal's claim C18 said otherwise and is wrong. This spec keeps the test green.
- [x] **Where do the packaged packs live?** — *Resolved by the owner (2026-12-31)*: `parrot/sdd/conventions/packs/<name>.yaml`, not `sdd/_assets/rules/packs/`. `_assets/` is the install-target tree with a generated manifest and a test that pins its rule files (M4).
- [x] **How is a skipped conventions file taken back?** — `--regenerate-conventions` overwrites a safe target with a valid non-empty render (M7, AC17). `--adopt` moves to Spec 2 with `wikitoolkit standing import`.
- [x] **User pack with a packaged name?** — *Resolved by the owner (2026-12-31)*: the user pack wins and replaces the packaged pack, with a warning (M4, AC8).

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (exploration document status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/standing-memory.md` — create: the note format, the store, the caps, the lint
    findings, index repair, coder write protection and the two `wikitoolkit standing` commands.
  - `wiki/sdd-tooling/sdd/generated-conventions.md` — create: packs and the user pack directory,
    stack signals and params, the render layout and markers, ownership through the receipt,
    `--regenerate-conventions`, reserved targets, empty-render retirement, literal dollar
    escaping, committing the receipt, file scoping and what Claude seats receive.
- **API modules**:
  - `parrot.memory.standing`
  - `parrot.sdd.conventions`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-31 | Jesus Lara (drafted with Claude) | Initial draft from the FEAT-1104 proposal |
| 0.2 | 2026-12-31 | Codex | Review revisions for target safety, lint preflight, retirement, coder protection, receipt migration, pack escaping and fallback tests (AC36–AC42) |
