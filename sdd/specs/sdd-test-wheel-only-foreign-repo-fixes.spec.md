---
type: feature
base_branch: dev
feature_id: FEAT-922
projects: [ai-parrot]
tags: [sdd, wheel, navconfig, lazy-imports, ledger-fix]
discovered_from: issue:f82571ff889e
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: wheel-only foreign repo — `parrot sdd` helpers and the procedure plane without a navconfig project

**Feature ID**: FEAT-922
**Date**: 2026-12-01
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Two open ledger issues, drained by `/sdd-fix` as group `fixgroup:6abf945349ab` (both found while fixing FEAT-915):

- `issue:f82571ff889e` (major) — in a foreign repository served by the built wheel (no navconfig `env/` directory),
  9 of the 115 documented `parrot sdd` invocations exit with a traceback:
  `FileExistsError: NavConfig initialization failed: environment assets are missing`. They are `procedure brief`,
  4 × `task finalize` (bare `--help` included) and 4 × `task review prepare|record|validate`.
- `issue:0f0861c130bc` (minor) — after `parrot sdd install` in the same repository, `sdd/procedures/sdd-workflow.yaml`
  exists but `.parrot/procedure/procedures.json` does not, so the FEAT-891 procedure plane is never built.

Both reproduced on `origin/dev` `de3bcddd40` (baseline tree, `pytest -m ''`, ~58 s):
`test_install_then_every_documented_helper_invocation` (9/115 failed) and `test_wheel_only_procedure` (`:885`).

**Root cause (one cause, two symptoms).** `navconfig.bootstrap()` is lazy. It runs on first access to `config`,
`BASE_DIR` and the other lazy names, and `navconfig.logging` reaches them at import. In a project without `env/` it
raises `FileExistsError`. The three helpers never use navconfig. They reach it through **eager package `__init__`
modules**: importing a submodule always runs every parent package's `__init__` first.

```
procedure.py → knowledge/wiki/procedure/producers.py → parrot.skills.models
   → skills/__init__.py (eager) → skills/prompt.py → parrot.bots.prompts → bots/__init__.py (eager)
   → bots/abstract.py → navconfig.logging → bootstrap()  ✗
finalize_task.py / review_checkpoint.py → flows/dev_loop/sdd_coder/models.py
   → knowledge/wiki/ledger/coder_reviews.py → parrot.memory.dynamics.models
   → memory/__init__.py (eager) → memory/abstract.py → navconfig.logging  ✗
   → (memory lazy) memory/dynamics/models.py → parrot.memory.episodic.models → episodic/__init__.py (eager)
     → episodic/backends/faiss.py → parrot.utils → navconfig.logging  ✗
   → sdd_coder/models.py → flows/dev_loop/models → session_state.py → parrot.bots.flows.core.gates
     → bots/__init__.py, bots/flows/__init__.py, bots/flows/core/__init__.py (all eager) → core/fsm.py → navconfig ✗
     → (those lazy) gates/host.py → parrot.human.models → human/__init__.py (eager) → channels/cli.py → navconfig ✗
```

`issue:0f0861c130bc` is the first chain plus a second one. `installer._install_procedure_index_step`
(`installer.py:1506`) imports `parrot.sdd.scripts.procedure` inside `try: … except Exception` and reports
`procedure index: skipped (FileExistsError: NavConfig initialization failed …)`. The test discards that line, so the
failure looked silent. With the import chain cut, `procedure.build()` still fails at run time:
`skills/parsers.py:65 resolve_skill_max_tokens()` imports `parrot.conf` (a navconfig consumer), and it catches only
`ImportError`.

Both fixes were prototyped on the baseline tree, and both wheel tests passed (2 passed, 54 s).

### Goals
- Every documented `parrot sdd` helper invocation runs from the wheel in a repository without `env/`, with no traceback
  (`issue:f82571ff889e`).
- `parrot sdd install` builds `.parrot/procedure/procedures.json` in such a repository (`issue:0f0861c130bc`).
- Fast regression tests, with no wheel build, that fail on today's `dev`.

### Non-Goals (explicitly out of scope)
- Changing navconfig, or scaffolding an `env/` directory for foreign repositories.
- Making `parrot.bots` (or any other package) usable without navconfig at run time. Only the import of the
  **package** becomes cheap; touching `AbstractBot` still bootstraps navconfig as today.
- Lazifying packages that are not on the three helpers' import paths.
- Any change to the helpers' own code (`procedure.py`, `finalize_task.py`, `review_checkpoint.py`): they import
  only what they use.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c01ff048acd04f35cab761e4da4778b014764a040349072774a86479fd742899 evaluation_digest=sha256:1baa066b6f5a3abe8605cbaf70aeab6fef4b6ea8b2f889c9d1f2327d828514e5 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — lazy package exports (PEP 562).** Seven package `__init__` modules on those chains stop importing their
submodules eagerly. Each keeps its public names and `__all__` exactly as today. It moves the imports under
`if TYPE_CHECKING:` (for type checkers and IDEs) and resolves each name on first attribute access through a module
`__getattr__` that imports the owning submodule, caches the value in `globals()` and returns it. A `__dir__` lists the
lazy names. The repository already uses this pattern in `parrot/bots/__init__.py` (`_LAZY_ATTRS`),
`parrot/memory/__init__.py` (`_DREAM_EXPORTS`), `parrot/memory/agent_memory/__init__.py` and
`parrot/human/__init__.py` (`_LAZY_EXPORTS`), so M1 extends existing maps rather than inventing one:

| Package `__init__` | Today | After |
|---|---|---|
| `parrot/skills/__init__.py` | 12 eager `from .x import …` | one `_LAZY_EXPORTS` map (`name → submodule`) |
| `parrot/memory/__init__.py` | 13 eager imports + lazy dream exports | all names in `_LAZY_EXPORTS`; `_DREAM_EXPORTS` kept |
| `parrot/memory/episodic/__init__.py` | 8 eager imports | `_LAZY_EXPORTS` |
| `parrot/bots/__init__.py` | `AbstractBot`, `BaseBot`, `Agent`, `BasicAgent` eager | added to the existing `_LAZY_ATTRS` |
| `parrot/bots/flows/__init__.py` | eager re-exports of core/crew/agents/tools/flow | `_LAZY_EXPORTS` (`name → (submodule, attr)`) |
| `parrot/bots/flows/core/__init__.py` | eager re-exports | `_LAZY_EXPORTS` |
| `parrot/human/__init__.py` | eager models/channels/manager/tool/node + lazy channels | all names in the existing `_LAZY_EXPORTS` |

`parrot/human/__init__.py` keeps its `extend_path` line and its `set_/get_default_human_manager` functions. Their
`Optional[HumanInteractionManager]` annotations become string annotations, because the name is no longer bound at
import time.

**M2 — skill token limit without a navconfig project.** `resolve_skill_max_tokens()` (`skills/parsers.py:60`) already
falls back to `SkillDefinition.MAX_TOKENS` when `parrot.conf` cannot be imported. It now treats
`OSError` the same way (`except (ImportError, OSError):`). navconfig raises `FileExistsError` / `FileNotFoundError`
(both `OSError`) when the project has no environment assets (`navconfig/kardex.py` `load_environment`). An explicit
argument, or a loadable `parrot.conf`, still wins, so a configured deployment behaves exactly as today.

**M3 — diagnosable wheel test.** `_install_all_hosts()` in `test_wheel_only_foreign_repo.py` returns the install's
stdout. `test_wheel_only_procedure` puts the `procedure index:` action line into its assertion message, so a future
skip names its own reason rather than failing as `assert False`.

### Component Diagram
```
parrot sdd <noun> <verb> ─→ parrot.sdd.scripts.<helper> ─→ submodule imports
                                                           │ (package __init__ runs first)
                     M1: lazy __init__ (no eager submodules) ┘ ─→ navconfig never reached at import
installer._install_procedure_index_step ─→ procedure.build ─→ skills.parsers.resolve_skill_max_tokens
                                                              └ M2: OSError → SkillDefinition.MAX_TOKENS
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `from parrot.<pkg> import Name` (every caller) | unchanged | resolved by `__getattr__` on first access |
| `parrot.sdd.installer._install_procedure_index_step` | unchanged | now builds instead of reporting `skipped` |
| `parrot.skills.parsers.resolve_skill_max_tokens` | modifies | one `except` clause |
| `test_wheel_only_foreign_repo.py` | modifies | `_install_all_hosts` return value, one assertion message |

### Data Models
None.

### New Public Interfaces
None. Every package keeps the same public names and `__all__`.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: lazy package exports | yes | per-package map + `__getattr__`/`__dir__` fixed in §2; names and `__all__` unchanged | — |
| M2: token-limit fallback | yes | `except (ImportError, OSError):` | — |
| M3: wheel-test diagnostics | yes | return value + assertion message fixed in §2 | — |

### Module 1: lazy package exports
- **Path**: the seven `__init__.py` files in the §2 table.
- **Responsibility**: importing any submodule of these packages loads no sibling submodule, and so never reaches the
  navconfig bootstrap.
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/skills/__init__.py  (modifies :32-92)
  _LAZY_EXPORTS: dict[str, str] = {"Skill": ".models", ...}  # every name now imported eagerly
  def __getattr__(name: str) -> Any:
      """Import the owning submodule on first access, cache the value in globals(), return it."""
  def __dir__() -> list[str]:
      """globals() ∪ lazy names."""
  ```

### Module 2: token-limit fallback
- **Path**: `packages/ai-parrot/src/parrot/skills/parsers.py`
- **Responsibility**: no deployment setting available (no `parrot.conf`, or navconfig cannot bootstrap) → class default.
- **Depends on**: nothing.

### Module 3: wheel-test diagnostics
- **Path**: `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- **Responsibility**: a missing procedure plane reports the installer's own reason.
- **Depends on**: M1, M2 (the test only passes with both).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_helper_runs_help_without_navconfig_project[procedure|finalize_task|review_checkpoint]` | M1 | fresh interpreter, `navconfig.bootstrap` replaced by a function raising `FileExistsError`; import the helper and run `main(["--help"])`: exit code 0, no traceback |
| `test_helper_import_does_not_bootstrap_navconfig[...]` | M1 | same subprocess: importing the helper module leaves `navconfig._bootstrapped` false |
| `test_procedure_index_builds_without_navconfig_project` | M2 | same prelude; deploy the packaged `sdd-workflow.yaml` into a tmp root, run `_install_procedure_index_step(root, {})`: action line says `built`, `.parrot/procedure/procedures.json` exists |
| `test_skill_max_tokens_falls_back_when_navconfig_cannot_bootstrap` | M2 | `resolve_skill_max_tokens()` returns `SkillDefinition.MAX_TOKENS` when importing `parrot.conf` raises `FileExistsError` |
| `test_package_exports_resolve_lazily` | M1 | for each lazified package: every `__all__` name resolves through `getattr`, and `dir()` lists it |

### Integration Tests
| Test | Description |
|---|---|
| `test_install_then_every_documented_helper_invocation` | built wheel, foreign repo: 0/115 invocations fail (today 9/115) |
| `test_wheel_only_procedure` | built wheel, foreign repo: `procedures.json` built; `procedure check/next/list` exit 0 |

### Validation Contract

> The wheel tests are `integration`-marked and need `uv`; they build the wheel once per module (~55 s).
> The skills, memory, human, bots and flow files are importers of the lazified package roots.

tests:
- packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py
- packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py
- packages/ai-parrot/tests/sdd/test_procedure_assets.py
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_wheel_only_procedure
- packages/ai-parrot/tests/skills/test_routing.py
- packages/ai-parrot/tests/unit/test_skill_turn_wiring.py
- packages/ai-parrot/tests/integration/test_skill_on_demand.py
markers: none

### Test Data / Fixtures
```python
# Subprocess prelude shared by the fast tests: navconfig behaves as in a repository without env/.
PRELUDE = (
    "import navconfig\n"
    "def _no_project():\n"
    "    raise FileExistsError('NavConfig initialization failed: environment assets are missing (test)')\n"
    "navconfig.bootstrap = _no_project\n"
)
```

---

## 5. Acceptance Criteria

- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation`
      passes (0/115 failures) — `issue:f82571ff889e`.
- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_wheel_only_procedure` passes —
      `issue:0f0861c130bc`.
- [ ] The new fast tests fail on `origin/dev` and pass with the change.
- [ ] Every name in each lazified package's `__all__` still resolves (`from parrot.<pkg> import Name` unchanged).
- [ ] No regression in the Validation Contract operands, or in the skills/memory/human/bots test directories.
- [ ] `ruff check` clean on every changed file.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.installer import _install_procedure_index_step  # verified: installer.py:1506
from parrot.skills.parsers import resolve_skill_max_tokens       # verified: skills/parsers.py:60
from parrot.skills.models import SkillDefinition                 # verified: skills/models.py (MAX_TOKENS ClassVar)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/installer.py
def _install_procedure_index_step(root: Path, receipt: dict[str, Any]) -> list[str]:  # line 1506
    # returns [".parrot/procedure/procedures.json — built (<n> procedures)"] or ["procedure index: skipped (<reason>)"]

# packages/ai-parrot/src/parrot/skills/parsers.py
def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int:  # line 60; `except ImportError:` at line 66

# navconfig (site-packages, 3rd party)
def bootstrap() -> "Kardex": ...   # navconfig/__init__.py; module __getattr__ calls it for config/BASE_DIR/…
_bootstrapped: bool                # navconfig/__init__.py module global
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| package `__getattr__` | owning submodule | `importlib.import_module(name, __name__)` | pattern at `bots/__init__.py:44` |
| fast tests | helper `main(argv)` | subprocess `python -c` | `parrot/sdd/cli.py:371` dispatch |

### Does NOT Exist (Anti-Hallucination)
- ~~a navconfig "no project" mode or env var that skips bootstrap~~ — `SITE_ROOT` only relocates the project root.
- ~~`parrot._imports.lazy_package`~~ — `parrot/_imports.py` has `lazy_import`/`load_satellite_attr` for optional
  third-party modules, nothing for package exports.

### Edit Sites (Blueprint Anchors)

Verified against: `6c555b5dcb`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/skills/__init__.py` | MODIFY | `from .models import (` | `:32` | 1 |
| `packages/ai-parrot/src/parrot/memory/__init__.py` | MODIFY | `from .abstract import ConversationHistory, ConversationMemory, ConversationTurn` | `:3` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/__init__.py` | MODIFY | `from .cache import EpisodeRedisCache` | `:7` | 1 |
| `packages/ai-parrot/src/parrot/bots/__init__.py` | MODIFY | `from .abstract import AbstractBot` | `:10` | 1 |
| `packages/ai-parrot/src/parrot/bots/flows/__init__.py` | MODIFY | `from .core import (` | `:30` | 1 |
| `packages/ai-parrot/src/parrot/bots/flows/core/__init__.py` | MODIFY | `from .types import (` | `:17` | 1 |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | `from .models import (` | `:17` | 1 |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `        except ImportError:` | `:66` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `def _install_all_hosts(repo: Path, env: dict[str, str]) -> None:` | `:685` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Copy the existing lazy-export shape (`bots/__init__.py` `_LAZY_ATTRS` + `__getattr__` + `__dir__`). Cache the
  resolved value in `globals()`.
- Keep `__all__` byte-identical, and keep each package docstring (add one sentence on why exports are lazy, citing
  `issue:f82571ff889e`).
- `black` line length 120. In a worktree, run pytest with `PYTHONPATH=packages/ai-parrot/src`.

### Known Risks / Gotchas
- **Import side effects move.** `import parrot.bots` (no name access) no longer bootstraps navconfig or loads
  `parrot.bots.abstract`. A grep for attribute access on unimported submodules
  (`parrot.<pkg>.<submodule>.X` outside import lines and strings) found only docstring references. Name access
  (`from parrot.bots import Agent`) behaves as before.
- **Registries populated at import** (`NODE_REGISTRY` in `bots/flows/flow/flow.py`) are defined and filled in the
  same module, so lazy package roots do not empty them.
- The fast tests must run the helper in a **fresh interpreter**: pytest has usually bootstrapped navconfig already.
- `python -I` ignores `PYTHONPATH`; the subprocesses inherit the caller's environment instead.

### External Dependencies
None.

---

## Decisions

```yaml
schema_version: 1
document_id: sdd-test-wheel-only-foreign-repo-fixes
entries:
  - id: lazy-package-roots-on-helper-paths
    statement: The package roots on the import path of parrot sdd helpers (parrot.skills, parrot.memory, parrot.memory.episodic, parrot.bots, parrot.bots.flows, parrot.bots.flows.core, parrot.human) resolve their public exports lazily and import no submodule eagerly.
    relation: constrains
    about: [skills, memory, bots, sdd-tooling]
    targets: [file:packages/ai-parrot/src/parrot/skills/__init__.py, file:packages/ai-parrot/src/parrot/memory/__init__.py, file:packages/ai-parrot/src/parrot/bots/__init__.py]
    contradicts: []
    supersedes: []
    rationale: "Importing any submodule runs every parent __init__; an eager root drags navconfig's bootstrap into import-light helpers that run in repositories without env/ (issue:f82571ff889e)."
    rejected_alternatives:
      - "Lazy imports inside the three helpers only — their run-time paths still need sdd_coder models and skill models, so the chains are reached at run time."
      - "Scaffold a navconfig env/ for foreign repositories — bootstrap also chdirs and loads .env secrets; helpers must not depend on it."
      - "Restructure sdd_coder/models.py and the memory model modules to avoid the packages — much larger change for the same effect."
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:c01ff048acd04f35cab761e4da4778b014764a040349072774a86479fd742899 evaluation_digest=sha256:1baa066b6f5a3abe8605cbaf70aeab6fef4b6ea8b2f889c9d1f2327d828514e5 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, sdd-tooling, skills, tools
- Unmapped tags: lazy-imports, ledger-fix, navconfig, wheel
- Targets resolved: 3/3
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
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "lazy-imports",
      "ledger-fix",
      "navconfig",
      "wheel"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:1baa066b6f5a3abe8605cbaf70aeab6fef4b6ea8b2f889c9d1f2327d828514e5",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c01ff048acd04f35cab761e4da4778b014764a040349072774a86479fd742899",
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
    "structural_revision": "sha256:c79c1274655b1f2abaf44394685b4af09adf3b143b962c3e93884c60cdef3568",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Reuse the parent FEAT-915? — *Resolved (/sdd-fix research)*: no. FEAT-915 (`sdd-cli-fixes`) is completed
  (`completed_at` 2026-11-30) and listed both issues as out of scope.
- [x] Q2. Lazy package roots, or lazy imports in the helpers? — *Resolved*: lazy roots (see Decisions). The helpers'
  run-time paths need the model modules, so only cutting the parent `__init__` chain removes navconfig.
- [x] Q3. Is `issue:0f0861c130bc` a separate cause? — *Resolved*: same import chain (installer swallows the
  `FileExistsError`), plus `resolve_skill_max_tokens()` catching only `ImportError` (M2).

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

Policy `none`: no wiki page documents these package roots' import behaviour. Each package docstring gets one sentence
on why its exports are lazy.
