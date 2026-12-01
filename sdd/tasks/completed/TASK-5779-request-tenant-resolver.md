# TASK-5779: Neutral request-tenant resolver shared by skills and glossary

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. The skills subsystem resolves a request's tenant (explicit → `ctx.kwargs["tenant"]` →
bound ContextVar → instance default, then validation) inside `SkillRegistryMixin._resolve_tenant`. The
glossary mixin (TASK-5796) needs the same chain *before* `BaseBot` binds the tenant, so the chain moves
to a neutral module `parrot/utils/tenancy.py`. `parrot.skills.tenancy` keeps every current name as a
re-export; skills behaviour must not change.

---

## Scope

- Create `parrot/utils/tenancy.py` with `RESERVED_TENANT_NAMES` (moved, plus `"glossary"` and
  `"_glossary"`), `validate_tenant_id` (moved unchanged), `current_request_tenant`,
  `bind_request_tenant`, `reset_request_tenant`, `select_request_tenant` and `resolve_request_tenant`.
- In `parrot/skills/tenancy.py`, replace the moved definitions with re-exports so
  `from parrot.skills.tenancy import RESERVED_TENANT_NAMES, validate_tenant_id, current_skill_tenant,
  bind_skill_tenant, reset_skill_tenant` keeps working and returns the same objects / behaviour.
- Make `SkillRegistryMixin._resolve_tenant` delegate candidate selection to `select_request_tenant`
  and validation to `validate_tenant_id`, keeping its `tenant_based` gate and one-time debug log.
- Write `packages/ai-parrot/tests/skills/test_request_tenant_binding.py`.

**NOT in scope**: `parrot/bots/base.py` (`_resolve_call_tenant` / `_bind_call_tenant` stay as they are —
spec §6 Does NOT Exist); any glossary code; renaming or removing any skills name.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/utils/tenancy.py` | CREATE | Neutral resolver and binding API |
| `packages/ai-parrot/src/parrot/skills/tenancy.py` | MODIFY | Re-export moved names; keep skill aliases |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `_resolve_tenant` delegates to the neutral helpers |
| `packages/ai-parrot/tests/skills/test_request_tenant_binding.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.observability.context import current_tenant      # verified: parrot/observability/context.py:85
from parrot.utils.paths import secure_path, validate_path_segment  # verified: parrot/skills/tenancy.py:16
from parrot.utils.helpers import RequestContext               # verified: parrot/utils/helpers.py:7
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/tenancy.py
RESERVED_TENANT_NAMES: frozenset[str] = frozenset({...})       # line 24 — skills, learned, tenants, prompts,
                                                               #   queries, kb, documents, flows, routes, _drafts,
                                                               #   _shared, experts, knowledge, governance
TENANTS_DIRNAME: Final[str] = "tenants"                        # stays in skills
SKILLS_DIRNAME: Final[str] = "skills"                          # stays in skills
def validate_tenant_id(value: str) -> str:                     # line 46
    validate_path_segment(value, name="tenant id")
    if value.lower() in RESERVED_TENANT_NAMES:
        raise ValueError(f"Reserved tenant id: {value!r}")
    return value
_skill_tenant = current_tenant                                 # line 94
def current_skill_tenant() -> Optional[str]                    # returns _skill_tenant.get()
def bind_skill_tenant(tenant: Optional[str]) -> Token          # returns _skill_tenant.set(tenant)
def reset_skill_tenant(token: Token) -> None                   # _skill_tenant.reset(token)

# packages/ai-parrot/src/parrot/skills/mixin.py
class SkillRegistryMixin:
    tenant_based: bool = False
    def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]:  # line 146
        # current body: candidates = (explicit, ctx.kwargs.get("tenant"), current_skill_tenant(),
        #   getattr(self, "_tenant_id", None) or type(self).tenant_id); chosen = first non-None;
        # if not self.tenant_based: one-time debug "tenant_based=False: ignoring skill tenant %r"; return None
        # if chosen is None: return None; return validate_tenant_id(chosen)
```

### Does NOT Exist
- ~~`parrot.utils.tenancy`~~ — created by this task.
- ~~A neutral tenant ContextVar other than `current_tenant`~~ — reuse `parrot.observability.context.current_tenant`; do not create a new ContextVar.
- ~~`select_request_tenant` / `resolve_request_tenant` anywhere today~~ — created here.
- Note: `parrot/bots/base.py:87` has a private `_resolve_call_tenant(tenant, ctx)`; leave it untouched.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/utils/tenancy.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/skills/tenancy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/skills/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/skills/test_request_tenant_binding.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#validate_tenant_id",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#current_skill_tenant",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#bind_skill_tenant",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#reset_skill_tenant",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_tenant"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Behaviour of every skills entry point stays byte-for-byte identical, including the case where
  `tenant_based=False` and the candidate is an *invalid* id: today that returns `None` without raising.
  That is why selection (`select_request_tenant`, no validation) and validation are separate functions.
- `parrot/utils/tenancy.py` must not import anything from `parrot.skills` (it is the lower layer).
- `RESERVED_TENANT_NAMES` gains `"glossary"` and `"_glossary"` because the glossary layout
  (`AGENTS_DIR/{agent}/glossary`, `AGENTS_DIR/_glossary`) would otherwise collide with a tenant of that name.

### References in Codebase
- `packages/ai-parrot/src/parrot/skills/tenancy.py:22-112` — code being moved / aliased
- `packages/ai-parrot/src/parrot/bots/base.py:87` — the call-tenant precedence this resolver matches

---

## Implementation Blueprint

### Steps (in order)
1. Create `parrot/utils/tenancy.py` from the block below — *why*: one resolution chain for skills and glossary.
2. Edit `parrot/skills/tenancy.py`: delete the `RESERVED_TENANT_NAMES` literal and the `validate_tenant_id`
   body, import both from `parrot.utils.tenancy`; make the three skill functions call the request-tenant
   functions — *why*: existing importers keep working with unchanged objects.
3. Edit `SkillRegistryMixin._resolve_tenant` to use `select_request_tenant` — *why*: removes the duplicated chain.
4. Write the tests; run the Validation Commands — *why*: AC "skills tests pass unmodified".

### `packages/ai-parrot/src/parrot/utils/tenancy.py` (CREATE)
```python
"""Neutral per-request tenant resolution shared by skills and glossary (FEAT-917)."""
from __future__ import annotations

from contextvars import Token
from typing import Any, Optional

from parrot.observability.context import current_tenant
from parrot.utils.paths import validate_path_segment

#: Directory names under an agent root that can never be tenant ids.
RESERVED_TENANT_NAMES: frozenset[str] = frozenset(
    {
        # FILL IN: copy every entry of parrot/skills/tenancy.py:24 verbatim (keep the comments) — bounded by
        #   "no skills behaviour change"
        "glossary",  # FEAT-917: AGENTS_DIR/{agent}/glossary
        "_glossary",  # FEAT-917: AGENTS_DIR/_glossary shared glossary
    }
)


def validate_tenant_id(value: str) -> str:
    """Return ``value`` when it is a safe, non-reserved tenant id.

    Raises:
        ValueError: If ``value`` is not a safe single path segment or is reserved.
    """
    validate_path_segment(value, name="tenant id")
    if value.lower() in RESERVED_TENANT_NAMES:
        raise ValueError(f"Reserved tenant id: {value!r}")
    return value


def current_request_tenant() -> Optional[str]:
    """Return the tenant bound to the current asyncio task, if any."""
    return current_tenant.get()


def bind_request_tenant(tenant: Optional[str]) -> Token:
    """Bind ``tenant`` for the current task and return its reset token."""
    return current_tenant.set(tenant)


def reset_request_tenant(token: Token) -> None:
    """Undo a prior :func:`bind_request_tenant` call."""
    current_tenant.reset(token)


def select_request_tenant(
    explicit: Optional[str] = None,
    ctx: Optional[Any] = None,
    default: Optional[str] = None,
) -> Optional[str]:
    """Return the first non-None of explicit, ``ctx.kwargs["tenant"]``, the bound tenant, ``default``.

    No validation is applied; callers that act on the value use :func:`resolve_request_tenant`.
    """
    # FILL IN: read ctx.kwargs only when it is a dict (mirror parrot/skills/mixin.py:146 body exactly)
    raise NotImplementedError


def resolve_request_tenant(
    explicit: Optional[str] = None,
    ctx: Optional[Any] = None,
    default: Optional[str] = None,
) -> Optional[str]:
    """Select the tenant like :func:`select_request_tenant` and validate it.

    Returns:
        The validated tenant id, or ``None`` when every candidate is ``None``.

    Raises:
        ValueError: When the chosen candidate is not a valid tenant id.
    """
    chosen = select_request_tenant(explicit, ctx, default)
    return None if chosen is None else validate_tenant_id(chosen)
```
**Why this shape**: the spec fixes the names `current_request_tenant`, `bind_request_tenant`,
`reset_request_tenant`, `resolve_request_tenant`; `select_request_tenant` is the unvalidated half the
skills gate needs. The ContextVar is the existing `current_tenant` (FEAT-710) — never a new one.

### `packages/ai-parrot/src/parrot/skills/tenancy.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'RESERVED_TENANT_NAMES: frozenset[str] = frozenset(' packages/ai-parrot/src/parrot/skills/tenancy.py)
# REPLACE the literal starting at `RESERVED_TENANT_NAMES: frozenset[str] = frozenset(` (verified: tenancy.py:24)
# and the function `def validate_tenant_id(value: str) -> str:` (verified: tenancy.py:46, occurrences: 1) with:
from parrot.utils.tenancy import (  # noqa: E402  re-exported: skills importers keep working
    RESERVED_TENANT_NAMES,
    bind_request_tenant,
    current_request_tenant,
    reset_request_tenant,
    validate_tenant_id,
)

# occurrences: 1 (verified: grep -c '_skill_tenant = current_tenant' packages/ai-parrot/src/parrot/skills/tenancy.py)
# KEEP `_skill_tenant = current_tenant` (verified: tenancy.py:94) and rewrite the three bodies below it:
def current_skill_tenant() -> Optional[str]:
    """Return the tenant bound to the current asyncio task, if any."""
    return current_request_tenant()


def bind_skill_tenant(tenant: Optional[str]) -> Token:
    """Bind ``tenant`` for the current task and return its reset token."""
    return bind_request_tenant(tenant)


def reset_skill_tenant(token: Token) -> None:
    """Undo a prior :func:`bind_skill_tenant` call."""
    reset_request_tenant(token)
```
**Why**: names, signatures and objects importers use stay identical. Place the import with the module's
other imports (top of file), not at line 24, and drop any import that becomes unused (`validate_path_segment`
stays if `tenant_skills_dir` still uses `secure_path`/`validate_path_segment` — check before removing).

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]:' packages/ai-parrot/src/parrot/skills/mixin.py)
# REPLACE the body of `_resolve_tenant` (verified: mixin.py:146), keeping its signature and docstring:
        chosen = select_request_tenant(
            explicit,
            ctx,
            getattr(self, "_tenant_id", None) or type(self).tenant_id,
        )
        # FILL IN: keep the existing `if not self.tenant_based:` one-time debug block and `return None` verbatim
        if chosen is None:
            return None
        return validate_tenant_id(chosen)
```
**Why**: same candidates, same order, same gate. Add `from parrot.utils.tenancy import select_request_tenant`
next to the module's existing tenancy import; keep `validate_tenant_id` imported from wherever it is today.

### FILL IN checklist
- [ ] `utils/tenancy.py::RESERVED_TENANT_NAMES` — every existing entry copied; bounded by "no skills behaviour change"
- [ ] `utils/tenancy.py::select_request_tenant` — ctx handling identical to the old mixin body
- [ ] `skills/mixin.py::_resolve_tenant` — `tenant_based=False` debug block preserved verbatim
- [ ] `test_request_tenant_binding.py` — all tests below implemented

---

## Acceptance Criteria

- [ ] `from parrot.utils.tenancy import resolve_request_tenant, select_request_tenant, bind_request_tenant` works.
- [ ] `parrot.skills.tenancy.validate_tenant_id is parrot.utils.tenancy.validate_tenant_id` and the same for
      `RESERVED_TENANT_NAMES`.
- [ ] Resolution order is explicit > `ctx.kwargs["tenant"]` > bound > default; an invalid chosen id raises
      `ValueError` in `resolve_request_tenant`.
- [ ] `"glossary"` and `"_glossary"` are reserved.
- [ ] Every existing skills tenant test passes unmodified.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_request_tenant_binding.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenancy.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py -q`
- `pytest packages/ai-parrot/tests/unit/test_ask_tenant_binding.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/skills/test_request_tenant_binding.py
import pytest

from parrot.utils import tenancy as neutral
from parrot.skills import tenancy as skills_tenancy


class _Ctx:
    def __init__(self, tenant):
        self.kwargs = {"tenant": tenant}


def test_resolution_order():
    """explicit > ctx > bound > default."""
    token = neutral.bind_request_tenant("bound")
    try:
        assert neutral.resolve_request_tenant("explicit", _Ctx("ctx"), "dflt") == "explicit"
        assert neutral.resolve_request_tenant(None, _Ctx("ctx"), "dflt") == "ctx"
        assert neutral.resolve_request_tenant(None, None, "dflt") == "bound"
    finally:
        neutral.reset_request_tenant(token)
    assert neutral.resolve_request_tenant(None, None, "dflt") == "dflt"
    assert neutral.resolve_request_tenant() is None


def test_invalid_tenant_raises():
    with pytest.raises(ValueError):
        neutral.resolve_request_tenant("../escape")
    with pytest.raises(ValueError):
        neutral.resolve_request_tenant("glossary")


def test_select_does_not_validate():
    assert neutral.select_request_tenant("../escape") == "../escape"


def test_skill_aliases_are_the_same_objects():
    assert skills_tenancy.validate_tenant_id is neutral.validate_tenant_id
    assert skills_tenancy.RESERVED_TENANT_NAMES is neutral.RESERVED_TENANT_NAMES
    token = skills_tenancy.bind_skill_tenant("acme")
    try:
        assert neutral.current_request_tenant() == "acme"
    finally:
        skills_tenancy.reset_skill_tenant(token)
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Read the spec; confirm every `Depends-on` task is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract before writing code; fix the contract first if anything moved.
4. Set this task `in-progress` in the index and commit only the index.
5. Implement from the blueprint, complete every `# FILL IN:`; never change a fixed signature or path.
6. Run the Validation Commands (prefix `PYTHONPATH=packages/ai-parrot/src` inside a worktree) and `ruff check`.
7. Commit only the files listed above, then close with `parrot sdd task close TASK-5779 wiki-glossary-terms verified`.
8. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (terra x2, sol x1) · Duration: 1152s · Tokens: n/a. All three attempts failed task validation because the engine lint autofix removed the RESERVED_TENANT_NAMES re-export (issue:681bedd01be1); restored with noqa in c8c22a4318 after merging attempt 3 by hand. Merge-tier run: 166 passed, 2 failed, both unrelated: order-dependent skill test (issue:1a14d2dda7dc, same failure with base skills sources) and stale CLI golden (issue:cfeee1f256a4). Review ref faeace92e714.

**Deviations from spec**: one noqa comment on the re-export line
