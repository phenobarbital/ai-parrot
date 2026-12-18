---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, ci]
tags: [sdd-packaging, architecture-boundary, entry-points, lint, decoupling]
---

# Brainstorm: SDD ↔ core boundary (first step of extracting the SDD flow)

**Date**: 2026-12-18
**Author**: Jesus Lara (decisions); drafted with Claude
**Status**: exploration
**Recommended Option**: A

---

## Problem Statement

The SDD flow lives inside the core distribution at `packages/ai-parrot/src/parrot/sdd/`. The owner
wants it out of the monorepo, in its own repository, so that it has its own release cadence and core
stops shipping tooling that a framework user never runs. That move is not possible today because the
two sides import each other.

Measured on `dev` `36d45f1a` (2026-12-17), against the same measurement on 2026-11-03:

| | 2026-11-03 | 2026-12-17 |
|---|---|---|
| Python in `parrot/sdd/` | ~12,250 lines | ~25,850 lines |
| Modules in `sdd/scripts/` | 32 | 54 |
| Distinct core modules imported by `parrot.sdd` | ~25 | 58 |
| Core files that name `parrot.sdd` | 9 | 18 |
| Test files that name `parrot.sdd` | 26 | 76 |

Two facts make this urgent:

1. **Core no longer imports without SDD.** In November every core → SDD import was lazy. Four are now
   at module level, one of them in `parrot/conf.py`, which almost everything imports.
2. **The coupling grows with every feature.** Nothing stops a new import in either direction, so each
   week of delay makes the extraction more expensive.

This feature does not create a package. It makes core independent of `parrot.sdd` and keeps it that
way, so that the later move is mechanical.

**Decision recorded here:** the "no `ai-parrot-sdd` satellite" clause of FEAT-633
(`sdd/specs/parrot-installer.spec.md`, Non-Goals; brainstorm line 48) is superseded. Its premise was
that the flow is markdown files; it is now ~25,850 lines of Python. The destination is a separate
repository. The spec that creates the package will amend FEAT-633; this feature only prepares for it.

## Constraints & Requirements

Owner decisions from the discovery rounds (2026-12-17/18):

- The end state is a separate repository with its own release, and a thinner core. A lighter install
  for foreign repositories is **not** a goal: the SDD package will depend on `ai-parrot`.
- The import name stays `parrot.sdd` (PEP 420 namespace, like `ai-parrot-embeddings`). No rename.
- `wikitoolkit` (`parrot.knowledge.wiki`) stays in core.
- `parrot/flows/dev_loop/sdd_coder/` stays in core for now.
- **No core file may name `parrot.sdd`** — not at module level, not lazily, not as a string. Core
  reaches SDD only through extension points that SDD registers.
- SDD owns the agent prompts. The dev-loop requires SDD and fails with a clear message without it.
- The direction SDD → core stays unrestricted in this feature.

Technical constraints:

- `import parrot.conf`, `parrot.cli`, `parrot.knowledge.wiki.cli` and `parrot.flows.dev_loop` must
  succeed with `parrot.sdd` absent.
- Hook lines already installed in foreign repositories (`parrot sdd worktree guard --hook`,
  `parrot sdd hooks dangerous-actions --hook`, `parrot sdd experience hook`) must keep working and
  must not get slower: they run on every Bash tool call.
- `parrot/launcher.py` is an OS-denied control file for sandboxed workers
  (`.claude/rules/worktree-management.md` §4); a change to it is a host-side change.
- No behavior change for a user who has SDD installed.
- No new third-party dependency.

---

## Options Explored

### Option A: Hard cut through core-owned seams

Core stops naming `parrot.sdd` in one feature. The 40 references in 18 files fall into five groups,
and each group gets one seam:

1. **Shared settings** (`conf.py`, `ledger/integration.py`, `ledger/sdd_meta.py`,
   `ledger/jira_export.py`, `wiki/cli.py`, `sdd_coder/engine.py`, `doctor.py`). The settings model
   for `sdd/config.json` and the worktree-root resolver move to a core module. `parrot.sdd.config`
   becomes a re-export of it, so SDD code and installed assets do not change.
2. **Small pure helpers** that core uses and that depend on nothing in SDD
   (`procedure_sources`, the sandbox `MODE_ENV` constant). They move to the core module that uses them.
3. **CLI and hook dispatch** (`cli/__init__.py`, `launcher.py`). Core discovers subcommands and hook
   fast paths from entry-point groups; SDD declares its own.
4. **SDD services the dev-loop calls** (agent prompts, worktree ensure, coder preflight, push
   protection, stale-base summary, agy permissions report, procedure briefs and probes). Core defines
   a provider protocol; SDD registers the implementation through an entry point; a missing provider
   raises one error type with an install hint.
5. **Doctor checks.** SDD contributes its checks through an entry-point group instead of `doctor.py`
   importing nine SDD symbols.

A lint rule and a guard test then keep the boundary closed.

✅ **Pros:**
- Meets the owner's rule in full; after it the package move is a directory move plus packaging.
- The seams are generic: the hard-coded CLI table already lists three other satellites.
- One error type and one message for "SDD is not installed", instead of nine ad-hoc `except` blocks.

❌ **Cons:**
- Touches 18 core files, three of them large and active (`feature_launcher.py`, `engine.py`, `doctor.py`).
- The provider protocol is a new public surface that must be kept stable once SDD lives elsewhere.
- Entry-point discovery on the hook fast path needs a latency check.

📊 **Effort:** Medium-High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `importlib.metadata` | entry-point discovery | stdlib; already used by `parrot.clients.factory` and `parrot.migrations.catalog` |
| `ruff` TID251 (`banned-api`) | ban `parrot.sdd` imports in core | already the merge gate; scoped with `per-file-ignores` |
| `pytest` | guard test for string references and an import-without-SDD test | existing |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/clients/factory.py` — entry-point group `parrot.clients`, the discovery pattern to copy
- `packages/ai-parrot/src/parrot/migrations/catalog.py` — second in-repo entry-point consumer
- `packages/ai-parrot/src/parrot/self_/doctor.py` — its absence-tolerant wording, reused for the single error message
- `ruff.toml` `[lint.flake8-tidy-imports.banned-api]` and `[lint.per-file-ignores]` — the existing ban mechanism

---

### Option B: Ratchet — freeze today's references, clean later

Add the lint rule and guard test now with an allowlist of the 18 files. No new reference can appear.
Fix only the four module-level imports in this feature; remove allowlist entries in later features.

✅ **Pros:**
- Small and safe; stops the growth immediately.
- Core imports without SDD after one short feature.

❌ **Cons:**
- Does not meet the owner's rule ("no core file names `parrot.sdd`"); 36 lazy references remain.
- The extraction stays blocked until the allowlist is empty, with no date for that.
- Allowlists tend to stay.

📊 **Effort:** Low

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `ruff` TID251 | ban plus per-file exemptions | existing |
| `pytest` | guard test with an allowlist | existing |

🔗 **Existing Code to Reuse:**
- `ruff.toml` `[lint.per-file-ignores]` — already carries per-file TID251 exemptions

---

### Option C: Process boundary — core talks to SDD only through the `parrot sdd` CLI

Core never imports SDD. Every call becomes a subprocess (`parrot sdd <noun> <verb> --json`) and core
parses the output. `feature_launcher.py` already does this for `worktree_root` and `ensure_worktree`.

✅ **Pros:**
- The strongest decoupling: the contract is a CLI, which is versionable and testable from outside.
- No provider protocol to design.

❌ **Cons:**
- A process start per call; unacceptable for the hook fast path and for `conf.py` at import time.
- Typed objects (`SddConfig`, `ProcedureSettings`) become JSON to re-validate on the core side.
- Several SDD functions used by core have no CLI verb today; each needs one.
- Core would still name `parrot.sdd` in `-m` strings unless every call goes through the `parrot` binary.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `asyncio.subprocess` | run the CLI without blocking | stdlib |
| `pydantic` | re-validate JSON payloads | existing dependency |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — the two existing subprocess calls
- `packages/ai-parrot/src/parrot/sdd/cli.py` — the noun/verb CLI

---

### Option D: Satellite first — move the package now, clean the imports afterwards

Create `packages/ai-parrot-sdd/` immediately (PEP 420, same import name), make core depend on it,
and remove the references later.

✅ **Pros:**
- Visible progress; the package and its release pipeline exist early.

❌ **Cons:**
- Core would depend on the satellite and the satellite on core: a circular dependency between
  distributions, which blocks the separate repository it is meant to enable.
- Moves 76 test files and the asset packaging while the code is still entangled.
- Contradicts the owner's chosen scope for this first feature.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `uv` workspace | new member distribution | existing |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot-embeddings/` — the PEP 420 satellite layout

---

## Recommendation

**Option A** is recommended because it is the only option that satisfies the owner's rule and leaves
the extraction unblocked. B stops the growth but leaves 36 references and no end date. C pays a
process start where latency matters most. D creates a circular dependency.

The cost is a wide diff in active files. Two things make that acceptable: the seams are few (five)
and each replaces many call sites with one pattern, and the work splits cleanly into independent
tasks per seam. Option B's lint rule is the first task of Option A with an allowlist that the
remaining tasks empty; the feature is done when the allowlist is gone.

---

## Feature Description

### User-Facing Behavior

- With SDD installed, nothing changes: every `parrot sdd …` command, every installed hook line, every
  `/sdd-*` command, `parrot self doctor` and the dev-loop behave as before.
- Without SDD, `parrot --help`, `wikitoolkit`, the bots and the server start normally. `parrot sdd …`
  and the dev-loop print one line that names the missing package and how to install it.
  `parrot self doctor` reports SDD as not installed instead of failing.
- A contributor who adds `import parrot.sdd` (or the string) to a core file gets a `ruff check`
  failure, or a guard-test failure, that names the seam to use instead.

### Internal Behavior

- **Settings seam.** A core module owns the `sdd/config.json` model, the repository-root finder and
  the worktree-root resolver. `parrot.sdd.config` re-exports them. The techwiki settings model it
  embeds either moves with it or is attached by SDD (open question).
- **Helper moves.** `procedure_sources` moves under `parrot.knowledge.wiki.procedure`; the sandbox
  mode environment-variable name moves to a core constant. SDD imports them from core.
- **Command seam.** Core reads an entry-point group for CLI subcommands and merges it with its own
  table. A second group serves hook fast paths: exact `argv` prefix → callable. The SDD entries are
  declared in the `ai-parrot` distribution for now and move with the package later.
- **Provider seam.** Core defines a protocol with the operations the dev-loop needs. Core resolves
  the provider once, lazily, from an entry-point group. No provider → one exception type.
- **Doctor seam.** Core runs the checks an entry-point group contributes.
- **Enforcement.** `ruff` bans `parrot.sdd` everywhere and exempts `parrot/sdd/**` and the tests. A
  guard test scans core sources for the literal `parrot.sdd` (covering `files("parrot.sdd")` and
  `-m` strings) and allows only the `[tool.parrot.sdd]` TOML table name. A second test imports the
  four entry modules with `parrot.sdd` blocked.

### Edge Cases & Error Handling

- **Hook latency.** Entry-point discovery reads distribution metadata. If it is measurably slower
  than today's direct import, the fast path keeps a static table in core that maps the three `argv`
  prefixes to a dotted path resolved with `importlib.import_module` — a string, so it needs a named
  exemption in the guard test. Measure before choosing.
- **Hook must not block the user.** The experience hook already returns 0 when its import fails; the
  seam keeps that. A missing guard hook must fail closed, as today.
- **`conf.py` at import time.** `WORKTREE_BASE_PATH` is computed during import; the resolver must be
  in core and import nothing heavy.
- **Sandboxed workers.** `launcher.py` is a denied control file; the task that edits it runs on the host.
- **Two providers registered.** Fail with both names; do not pick one.
- **Editable installs.** Entry points appear only after reinstalling the distribution metadata; the
  spec must state the command contributors run once.

---

## Capabilities

### New Capabilities
- `sdd-shared-settings`: core owns the `sdd/config.json` model and the worktree-root resolver. *If not built*: `parrot.conf` and the wiki ledger keep importing `parrot.sdd` at module level, so core cannot import without SDD.
- `cli-command-entry-points`: `parrot` subcommands and hook fast paths discovered from entry-point groups. *If not built*: `parrot/cli/__init__.py` and `parrot/launcher.py` keep naming `parrot.sdd`, breaking the owner's rule.
- `sdd-provider-seam`: a core protocol, resolved from an entry point, for the SDD services the dev-loop and the wiki call. *If not built*: 20 references in `dev_loop`, `dev_flow` and `knowledge/wiki` remain.
- `doctor-check-entry-points`: doctor checks contributed by other packages. *If not built*: `doctor.py` keeps nine SDD imports.
- `sdd-boundary-guard`: the lint rule, the string guard test and the import-without-SDD test. *If not built*: the boundary reopens with the next feature, as it did between November and December.

### Modified Capabilities
- `parrot-installer` (FEAT-633): its "no satellite package" Non-Goal is superseded as a decision; the spec text is amended by the later packaging feature.

### Deferred Capabilities
- Deferred: `ai-parrot-sdd-package` — creating `packages/ai-parrot-sdd/` and moving code, assets and tests; justified once this feature's guard is green with an empty allowlist.
- Deferred: `sdd-own-repository` — separate repository, CI and release; justified once the package exists and the provider protocol has been stable for a release.
- Deferred: `sdd-to-core-contract` — restricting which of the 58 core modules SDD may import; justified when the package leaves the monorepo.
- Deferred: `sdd-coder-relocation` — moving `dev_loop/sdd_coder` out of core; the owner keeps it in core for now.
- Deferred: `cli-table-migration` — moving `formdesigner`, `manuals` and `e2e` to the same entry-point group; nothing in this problem needs it.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/conf.py` | modifies | line 990 imports the resolver from core instead of `parrot.sdd.config` |
| `parrot/sdd/config.py` | modifies | becomes a re-export of the core settings module |
| `parrot/knowledge/wiki/ledger/{integration,sdd_meta,jira_export}.py` | modifies | import settings from core |
| `parrot/knowledge/wiki/procedure/{index,operations}.py`, `knowledge/lint/packs/procedure.py` | modifies | helper move plus provider seam |
| `parrot/knowledge/wiki/cli.py`, `claude_code/welcome.py` | modifies | settings from core; constant from core |
| `parrot/cli/__init__.py`, `parrot/launcher.py` | modifies | entry-point dispatch; `launcher.py` is a sandbox control file |
| `parrot/flows/dev_loop/{feature_launcher,_subagent_defs,worktree_environment,native_claude_sandbox}.py`, `sdd_coder/engine.py`, `flows/dev_flow/_subagent_defs.py` | modifies | provider seam; the two compatibility shims are removed or routed through it |
| `parrot/self_/doctor.py` | modifies | runs contributed checks |
| `packages/ai-parrot/pyproject.toml` | extends | new entry-point groups, declared for the in-tree SDD |
| `ruff.toml` | extends | `banned-api` entry and `per-file-ignores` |
| `packages/ai-parrot/tests/` | extends | guard test and import-without-SDD test |
| Installed hook lines in foreign repositories | depends on | must resolve unchanged |

No breaking change is intended. No new dependency.

---

## Code Context

### User-Provided Code

None.

### Verified Codebase References

All paths are relative to `packages/ai-parrot/src/`, verified on `dev` `36d45f1a`.

#### Module-level core → SDD imports (the four that break `import parrot` without SDD)
```python
# parrot/conf.py:990
from parrot.sdd.config import worktree_root as _worktree_root  # noqa: E402 -- pydantic-only module, no cycle
# parrot/knowledge/wiki/ledger/integration.py:31
from parrot.sdd.config import worktree_root
# parrot/knowledge/wiki/ledger/sdd_meta.py:23
from parrot.sdd.config import SddConfig, find_repo_root, load_sdd_config, worktree_root_setting
# parrot/knowledge/wiki/procedure/index.py:15
from parrot.sdd.scripts.procedure_sources import skill_directories, source_paths
```

#### Lazy and string references (36 more, same 18 files)
- `parrot/cli/__init__.py:194` — `"sdd": "parrot.sdd.cli"` in the subcommand table
- `parrot/launcher.py:410,416,425` — `experience_hook.main`, `worktree_environment.main`, `dangerous_actions.main`; the `argv` constants are at lines 400–402
- `parrot/self_/doctor.py:299,418,434,459,464,497,498,550,597` — `load_sdd_config`, `resolve_sandbox_mode`, `scan_deny_rules`, `worktree_test_isolation`, `legacy_migration_recipe`, `legacy_worktrees`, `worktree_root_scope`, `sdd_status`, `missing_tools`, `scan_paths`
- `parrot/flows/dev_loop/feature_launcher.py:572,593` — `-m parrot.sdd.scripts.worktree_root` / `ensure_worktree` as subprocess strings
- `parrot/flows/dev_loop/feature_launcher.py:910,940,1063,1215` — `coder_preflight`, `worktree_push_protection`, `worktree_sync.stale_base_summary`, `installer._agy_permissions_report`
- `parrot/flows/dev_loop/sdd_coder/engine.py:4331-4333` — `ProcedureSettings`, `load_sdd_config`, `procedure.render_brief`, `procedure_probes.SddProbeRunner`, `scope_for`
- `parrot/flows/dev_loop/_subagent_defs.py:115,123` and `parrot/flows/dev_flow/_subagent_defs.py:85` — `files("parrot.sdd") / "_assets" / …`
- `parrot/flows/dev_loop/worktree_environment.py:22`, `native_claude_sandbox.py:21` — compatibility shims
- `parrot/knowledge/wiki/cli.py:3899,3996` — `SddConfigError`, `load_sdd_config`, `ledger_destination`
- `parrot/knowledge/wiki/procedure/operations.py:104,105` — `procedure_advice.checkout_root`, `procedure_probes.SddProbeRunner`, `scope_for`
- `parrot/knowledge/wiki/ledger/integration.py:253` — `worktree_sync.in_sandbox`
- `parrot/knowledge/wiki/ledger/jira_export.py:15` — `JiraSyncSettings`
- `parrot/knowledge/wiki/claude_code/welcome.py:141,211` — `native_claude_sandbox.MODE_ENV`
- `parrot/knowledge/lint/packs/procedure.py:31` — `procedure_probes.PROBE_COSTS`

#### Classes & Signatures
```python
# parrot/sdd/config.py (389 lines; imports stdlib, pydantic and parrot.sdd.techwiki.config only)
class SddConfigError(ValueError): ...                                   # line 22
class ProcedureSettings(BaseModel): ...                                 # line 26
class JiraSyncSettings(BaseModel): ...                                  # line 49
class SddConfig(BaseModel): ...                                         # line 97
def ledger_destination(config: SddConfig) -> str: ...                   # line 169
def default_sdd_config() -> SddConfig: ...                              # line 174
def find_repo_root(start: Path | None = None) -> Path | None: ...       # line 179
class LegacyWorktreesError(RuntimeError): ...                           # line 197
def worktree_root_setting(override: str | None = None) -> str: ...      # line 201
def worktree_root(repo_root: Path, override: str | None = None) -> Path: ...  # line 221
def legacy_worktrees(repo_root: Path) -> list[Path]: ...                # line 236
def legacy_migration_recipe(repo_root: Path, paths: Sequence[Path]) -> list[str]: ...  # line 273
def load_sdd_config(root: Path | None = None) -> SddConfig: ...         # line 356
def write_default_config(root: Path) -> Path: ...                       # line 378

# parrot/sdd/scripts/procedure_sources.py (43 lines; stdlib only)
def skill_directories(root: Path) -> list[str]: ...                     # line 11
def skill_files(root: Path, directories: list[str]) -> list[Path]: ...  # line 26
def source_paths(root: Path, directories: list[str]) -> list[Path]: ... # line 41
```

#### Verified Imports
```python
from parrot.sdd.techwiki.config import TechwikiConfig   # parrot/sdd/config.py:16; that module imports stdlib + pydantic only
```

#### Key Attributes & Constants
- Entry-point group `parrot.clients` is consumed at `parrot/clients/factory.py:146`
- Entry-point discovery also at `parrot/migrations/catalog.py:27-37`; group `parrot.migrations` declared at `packages/ai-parrot/pyproject.toml:981`
- Console scripts: `parrot = "parrot.launcher:main_parrot"` (`packages/ai-parrot/pyproject.toml:214`), `wikitoolkit = "parrot.launcher:main_wikitoolkit"` (line 218)
- SDD package data is declared under `"parrot.sdd"` at `packages/ai-parrot/pyproject.toml:1047`
- `ruff.toml:113` selects `TID251`; `banned-api` table at line 125; `per-file-ignores` at line 138
- `sdd/config.json`: `base_branch: dev`, `hotfix_base: main`, `reviewer: codex`

### Does NOT Exist (Anti-Hallucination)
- ~~`packages/ai-parrot-sdd/`~~ — no such directory; this feature does not create it
- ~~`parrot_sdd`~~ — no such top-level package, and the owner chose not to rename
- ~~an entry-point group for `parrot` CLI subcommands~~ — the table in `parrot/cli/__init__.py` is hard-coded
- ~~an entry-point group for doctor checks or hook fast paths~~ — neither exists
- ~~a `banned-api` entry for `parrot.sdd` in `ruff.toml`~~ — not present
- ~~a core settings module for `sdd/config.json`~~ — `parrot.sdd.config` is the only one; the new module's name is an open question
- ~~Project areas listed in `sdd/CONVENTIONS.md`~~ — that section is an empty template; `projects` above follows the values used by `parrot-installer.spec.md`

---

## Parallelism Assessment

- **Internal parallelism**: good after the first task. The settings seam goes first because `conf.py`
  and the wiki ledger depend on it. The command seam, the provider seam, the doctor seam and the
  helper moves then touch disjoint files. The guard starts with an allowlist and each task removes
  its own entries.
- **Cross-feature independence**: conflicts are likely in `feature_launcher.py`, `sdd_coder/engine.py`,
  `doctor.py` and `parrot/sdd/installer.py`. In-flight indexes with pending tasks on `dev` that touch
  this area: `sdd-installer-fixes`, `sdd-coder-delivery-recovery`, `sdd-spec-ladder-check`,
  `scripts-migrate-index-fixes`, `ledger-issue-closure-reliability`.
- **Recommended isolation**: `mixed`.
- **Rationale**: the settings seam and the guard are sequential and small; the remaining seams are
  independent and benefit from separate sub-worktrees. The `launcher.py` task must run on the host.

---

## Open Questions

- [x] Final goal of the separation — *Owner: Jesus Lara*: own repository, independent release, thinner core. A lighter install for foreign repositories is not a goal.
- [x] Where `wikitoolkit` lives — *Owner: Jesus Lara*: stays in core.
- [x] What happens to `dev_loop/sdd_coder` — *Owner: Jesus Lara*: stays in core for now.
- [x] Scope of this first feature — *Owner: Jesus Lara*: boundary only; no package is created.
- [x] Import name after extraction — *Owner: Jesus Lara*: keep `parrot.sdd` (PEP 420).
- [x] What the lint rule forbids — *Owner: Jesus Lara*: every core → SDD reference, lazy ones and strings included.
- [x] Owner of the agent prompts — *Owner: Jesus Lara*: SDD; the dev-loop requires SDD and fails clearly without it.
- [x] FEAT-633's "no satellite" decision — *Owner: Jesus Lara*: superseded; recorded in this document.
- [ ] Name and location of the core settings module that takes over `parrot.sdd.config` — *Owner: Jesus Lara*
- [ ] Does `TechwikiConfig` move to core with `SddConfig`, or does SDD attach it to the settings model? — *Owner: Jesus Lara*
- [ ] Hook fast path: entry-point discovery or a static dotted-path table in core (one named exemption in the guard)? Needs a latency measurement first — *Owner: Jesus Lara*
- [ ] One provider protocol for all SDD services, or one small protocol per area (prompts, worktrees, procedures)? — *Owner: Jesus Lara*
- [ ] Do tests under `packages/ai-parrot/tests/` outside `tests/sdd/` (22 files) also stop naming `parrot.sdd` in this feature, or when the package moves? — *Owner: Jesus Lara*
- [ ] The two compatibility shims in `dev_loop/` (`worktree_environment.py`, `native_claude_sandbox.py`): delete them or route them through the provider? — *Owner: Jesus Lara*
