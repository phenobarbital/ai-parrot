# TASK-5806: Lazy package roots on the `parrot sdd` helper import paths

**Feature**: FEAT-922 — wheel-only foreign repo: `parrot sdd` helpers and the procedure plane without a navconfig project
**Spec**: `sdd/specs/sdd-test-wheel-only-foreign-repo-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:f82571ff889e`

---

## Context

From the built wheel, in a repository without a navconfig `env/` directory, `parrot sdd procedure brief`,
`task finalize` (even `--help`) and `task review prepare|record|validate` crash with
`FileExistsError: NavConfig initialization failed`. The helpers never use navconfig. They reach it because importing a
submodule runs every parent package `__init__`, and seven of those import their submodules eagerly (spec §1 shows the
chains). This task makes those seven package roots resolve their exports lazily (spec §2 M1).

---

## Scope

- Lazy exports (PEP 562 `__getattr__` + `__dir__`, imports under `if TYPE_CHECKING:`) in:
  `parrot/skills/__init__.py`, `parrot/memory/__init__.py`, `parrot/memory/episodic/__init__.py`,
  `parrot/bots/__init__.py`, `parrot/bots/flows/__init__.py`, `parrot/bots/flows/core/__init__.py`,
  `parrot/human/__init__.py`.
- Every `__all__` stays byte-identical. Every package docstring is kept and gains one sentence on why its exports are
  lazy (cite `issue:f82571ff889e`).
- New `packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py` with the M1 tests from spec §4.

**NOT in scope**: `resolve_skill_max_tokens` and the procedure-plane build (TASK-5807); the helpers' own modules; any
package not in the list above; `test_wheel_only_foreign_repo.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/__init__.py` | MODIFY | 12 eager imports → `_LAZY_EXPORTS` |
| `packages/ai-parrot/src/parrot/memory/__init__.py` | MODIFY | 13 eager imports → `_LAZY_EXPORTS`; `_DREAM_EXPORTS` kept |
| `packages/ai-parrot/src/parrot/memory/episodic/__init__.py` | MODIFY | 8 eager imports → `_LAZY_EXPORTS` |
| `packages/ai-parrot/src/parrot/bots/__init__.py` | MODIFY | 4 eager names → existing `_LAZY_ATTRS` |
| `packages/ai-parrot/src/parrot/bots/flows/__init__.py` | MODIFY | eager re-exports → `_LAZY_EXPORTS` |
| `packages/ai-parrot/src/parrot/bots/flows/core/__init__.py` | MODIFY | eager re-exports → `_LAZY_EXPORTS` |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | eager names → existing `_LAZY_EXPORTS`; string annotations |
| `packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py` | CREATE | M1 regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import navconfig  # 3rd party; navconfig/__init__.py defines bootstrap() and the module global _bootstrapped
from parrot.sdd.scripts import procedure, finalize_task, review_checkpoint  # each defines main(argv)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/__init__.py
# :10-12 eager: from .abstract import AbstractBot / from .base import BaseBot / from .agent import Agent, BasicAgent
# :34 _LAZY_ATTRS = {"BasicBot": ".basic", ...}; :44 def __getattr__(name: str); :66 def __dir__() -> list[str]

# packages/ai-parrot/src/parrot/memory/__init__.py
# :3-52 eager imports; :54 if TYPE_CHECKING: from .dream import (...); _DREAM_EXPORTS dict; def __getattr__(name: str)

# packages/ai-parrot/src/parrot/human/__init__.py
# :11-12 from pkgutil import extend_path; __path__ = extend_path(__path__, __name__)   ← keep first
# :17-34 eager imports; _LAZY_EXPORTS = {"TelegramHumanChannel": ".channels.telegram", "TeamsHumanChannel": ...}
# _default_manager: Optional[HumanInteractionManager] = None; set_/get_default_human_manager(...)

# helpers' parsers: procedure.main(argv) -> int (argparse, --help raises SystemExit(0));
# finalize_task.main(argv) -> int; review_checkpoint.main(argv) -> int
```

### Does NOT Exist
- ~~a shared lazy-export helper in `parrot._imports`~~: write each map inline, following `bots/__init__.py`.
- ~~`navconfig.is_bootstrapped()`~~: read the module global `navconfig._bootstrapped`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/flows/core/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/human/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/__init__.py#__getattr__",
    "sym:packages/ai-parrot/src/parrot/memory/__init__.py#__getattr__",
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#__getattr__"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Same public surface: every name in `__all__` must resolve through `getattr(pkg, name)`, and `from pkg import Name`
  must keep working for every name that works today.
- Cache resolved values in `globals()`. Raise `AttributeError(f"module {__name__!r} has no attribute {name!r}")` for
  unknown names.
- `parrot/human/__init__.py`: `extend_path` stays the first statement. The annotations that name
  `HumanInteractionManager` become strings.
- The tests run each helper in a **fresh interpreter** (`subprocess.run([sys.executable, "-c", code])`, inheriting
  `os.environ` so `PYTHONPATH` applies; not `-I`). The prelude replaces `navconfig.bootstrap` with a function raising
  `FileExistsError`, exactly as navconfig does without `env/`.
- `black` line length 120.

---

## Implementation Blueprint

### `parrot/skills/__init__.py` (MODIFY — same shape for memory/episodic, bots/flows, bots/flows/core)
```python
"""<existing docstring> + one sentence: exports resolve lazily (PEP 562), issue:f82571ff889e."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import (Skill, SkillVersion, ...)  # every former eager import, verbatim
    ...

_LAZY_EXPORTS: dict[str, str] = {"Skill": ".models", ...}  # one entry per formerly eager name


def __getattr__(name: str) -> Any:
    """Resolve a package export on first access and cache it."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to dir()."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


__all__ = [...]  # unchanged
```

### `tests/sdd/test_sdd_helpers_import_light.py` (CREATE)
```python
"""Regression for issue:f82571ff889e: `parrot sdd` helpers run without a navconfig project (no env/)."""

PRELUDE = "import navconfig\n" "def _no_project(): raise FileExistsError('...')\n" "navconfig.bootstrap = _no_project\n"
HELPERS = ("procedure", "finalize_task", "review_checkpoint")

@pytest.mark.parametrize("helper", HELPERS)
def test_helper_runs_help_without_navconfig_project(helper: str, tmp_path: Path) -> None: ...
    # subprocess: PRELUDE + import helper + main(["--help"]) → exit 0, "Traceback" not in stderr

@pytest.mark.parametrize("helper", HELPERS)
def test_helper_import_does_not_bootstrap_navconfig(helper: str, tmp_path: Path) -> None: ...
    # subprocess: import helper (real bootstrap left in place) → navconfig._bootstrapped is False

@pytest.mark.parametrize("package", LAZY_PACKAGES)
def test_package_exports_resolve_lazily(package: str) -> None: ...
    # every name in __all__ resolves via getattr and appears in dir()
```

---

## Acceptance Criteria

- [ ] The new tests fail on `origin/dev` (helpers traceback) and pass with the change.
- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation`
      passes (0/115 failures).
- [ ] The Validation Commands pass with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `ruff check` passes on every changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py packages/ai-parrot/tests/skills/test_routing.py packages/ai-parrot/tests/unit/test_skill_turn_wiring.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -m '' -q`

---

## Test Specification

See spec §4 Unit Tests (M1 rows) and Integration Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

**Completed by**: Claude Code (/sdd-fix fork, Opus 5.5) · 2026-12-01 · code commit `adb7febdcf`

- Seven package roots now resolve exports lazily (PEP 562): `parrot.skills`, `parrot.memory` (merged with the existing
  `_DREAM_EXPORTS`), `parrot.memory.episodic`, `parrot.bots` (4 names added to `_LAZY_ATTRS`), `parrot.bots.flows`,
  `parrot.bots.flows.core`, `parrot.human` (names added to the existing `_LAZY_EXPORTS`; `extend_path` kept first;
  `HumanInteractionManager` annotations are now strings). Every `__all__` is unchanged.
- How the chains were found: a fresh interpreter with `navconfig.bootstrap` replaced by a raising function, importing
  each helper and printing the parrot frames of the traceback, iterated until clean. Seven roots were needed, more
  than spec §1 first listed for the memory chain (`episodic` → `backends/faiss.py` → `parrot.utils`) and the gates chain
  (`parrot.human` → `channels/cli.py`).
- New `tests/sdd/test_sdd_helpers_import_light.py`: 20 tests. On `origin/dev` code, 6 fail (3 × `--help` tracebacks,
  3 × navconfig bootstrapped at import). All 20 pass with the change.
- Validation: `test_sdd_helpers_import_light.py` + `test_sdd_cli_import_light.py` + `skills/test_routing.py` +
  `unit/test_skill_turn_wiring.py` → 47 passed. `pytest -m '' …::test_install_then_every_documented_helper_invocation`
  → 1 passed (0/115 failures; it was 9/115 on the baseline tree `de3bcddd40`).
- Regression sweep (equivalent prototype on the baseline tree; `tests/{skills,memory,human,bots,test_flow_primitives,
  flows,sdd,unit}`, `-n 8`): 11894 passed, 203 failed, 72 errors. 245 of the failing ids also fail on clean
  `origin/dev`. The other 30 all pass when re-run in isolation with the change: they are cross-test pollution in the
  big xdist run (`'test_scope' is not a package`, duplicate-class `isinstance` failures after `sys.modules` purges).
  Import-lightness and module-purging suites (`test_lazy_imports.py`, `test_minimal_install.py`, `bots/prompts`, …)
  give the same 17 failure ids with and without the change. `tests/memory/unified/test_cross_session_recall.py::
  test_user_knowledge_reaches_new_session` fails on clean `origin/dev` too (pre-existing).
- No deviation from the spec. `ruff check` is clean. `black` was applied to the four files that were black-clean
  before. `bots/flows/__init__.py`, `bots/flows/core/__init__.py` and `human/__init__.py` were not black-clean on dev,
  so they were left unformatted to keep the diff focused.
