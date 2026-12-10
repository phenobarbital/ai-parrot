# TASK-6311: Fresh and assurance-aware PDP helpers (`parrot.auth.session_pdp`)

**Feature**: FEAT-1005 — Fresh and assurance-aware PDP decisions in AbstractBot.session()
**Spec**: `sdd/specs/bots-abstract-fixes-4.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:589d68ffdf5c`
**Discovered-from**: `issue:e4a30c5d889b`
**Claim actor**: `agent:sdd-fix:76e3f2dd`

---

## Context

Implements spec Module 1 (§3) of FEAT-1005. navigator-auth's `PolicyEvaluator` caches decisions
under a key that has no roles (`issue:589d68ffdf5c`: a revoked role stays allowed until the entry
expires), and its Rust engine ignores `conditions.context` (`issue:e4a30c5d889b`: an `mfa: true`
policy allows users without MFA). This task adds the two duck-typed helpers that let
`AbstractBot.session()` (TASK-6312) take a fresh decision and refuse an allow whose winning policy
demands an assurance level the request lacks. Read spec §2 Overview and §2 Data Models first: the
rules are fixed there.

---

## Scope

**Ladder**: R7 · reuses `PolicyEvaluator.invalidate_cache` / `.check_access` / `._index.all()` (installed navigator-auth 0.29.0) · est. ~90 LOC

- Create `packages/ai-parrot/src/parrot/auth/session_pdp.py` with `ASSURANCE_CONDITION_KEYS`,
  `evaluator_cache_user`, `check_access_fresh` and `unmet_assurance_conditions`, exactly as the
  spec's §3 Module 1 Interface Skeleton declares, plus private helpers.
- Create `packages/ai-parrot/tests/unit/auth/test_session_pdp.py` with the 13 M1 unit tests of
  spec §4.

**NOT in scope**: wiring into `AbstractBot.session()` (TASK-6312); the wiki page (TASK-6313); any
change to navigator-auth, `pyproject.toml` or `uv.lock`; the other `check_access` callers (spec §1
Non-Goals).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_pdp.py` | CREATE | The helpers |
| `packages/ai-parrot/tests/unit/auth/test_session_pdp.py` | CREATE | M1 unit tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified on `origin/dev` `1d3891abc1` and the installed navigator-auth 0.29.0
> (`uv.lock`). Use these exact imports and signatures.

### Verified Imports
```python
# session_pdp.py: standard library only — NO navigator-auth import at module level (spec AC9)
import logging
from collections.abc import Mapping
from typing import Any

# tests only
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.abac import pdp as pdp_module                    # stub AuditLog as the existing session tests do
from navigator_auth.abac.context import EvalContext                  # navigator_auth/abac/context.py:82
from navigator_auth.abac.policies.resources import ResourceType      # same import abstract.py:163 uses
from parrot.auth.pbac import setup_pbac                              # packages/ai-parrot/src/parrot/auth/pbac.py:69
```

### Existing Signatures to Use
```python
# navigator_auth/abac/policies/evaluator.py (installed 0.29.0 — dependency, read-only)
@dataclass
class EvaluationResult:                       # line 63
    allowed: bool
    effect: PolicyEffect
    matched_policy: Optional[str] = None      # the winning policy's name
    reason: str = ""
    evaluation_time_ms: float = 0.0
    cached: bool = False
class PolicyIndex:                            # line 84
    def all(self) -> List[ResourcePolicy]: ...            # line 129
class PolicyEvaluator:                        # line 194
    _index: PolicyIndex
    def invalidate_cache(self, user_id: str = None) -> None: ...   # line 396 — falsy user_id clears the WHOLE cache,
                                                                   #   else drops keys whose [0] == str(user_id)
    def check_access(self, ctx, resource_type, resource_name, action, env=None,
                     owner_reports_to=None, org_id=1, client_id=1) -> EvaluationResult: ...   # line 410
    def get_stats(self) -> Dict[str, Any]: ...  # line 584 — keys include cache_size, cache_hits, cache_misses
# check_access's cache-key user component (mirror it EXACTLY in evaluator_cache_user):
#   try:
#       user_id = ctx.userinfo.get('username', ctx.userinfo.get('user_id', 'anonymous')) if ctx.userinfo else 'anonymous'
#   except (AttributeError, TypeError):
#       user_id = 'anonymous'
#   ...key component is str(user_id)
# check_access never reads self._index (it serializes policies to JSON for the Rust engine).

# navigator_auth/abac/policies/abstract.py — AbstractPolicy.__init__ sets self.conditions: dict = {} (line 91),
#   replaced by the conditions dict when one is given (lines 103-104).
# ResourcePolicy (resource_policy.py:7) is loaded with conditions=policy_data["conditions"]["context"],
#   so policy.conditions IS the YAML's conditions.context mapping, e.g. {"mfa": True}.

# navigator_auth/abac/context.py
class EvalContext(dict, MutableMapping):      # line 82
    store: dict    # the values; __init__ sets store["mfa"] = bool(userinfo.get("mfa", False)),
                   #   store["auth_method"] = userinfo.get("auth_method"); there is no "amr" key in 0.29.0
    def __missing__(self, key): return False  # line 151
    def __getattr__(self, key): ...           # line 192 — returns store[key], raises AttributeError when missing

# packages/ai-parrot/src/parrot/auth/pbac.py:69
def setup_pbac(app, policy_dir=..., cache_ttl: int = 30, ...) -> tuple[pdp, evaluator, guardian]: ...
```

### Does NOT Exist
- ~~`eval_ctx["mfa"]`~~ returning the stored value. `EvalContext` subclasses `dict` but keeps
  values in `.store`, so item access hits `__missing__` and **always returns `False`** (verified
  2026-12-10). Read context values with `getattr(eval_ctx, key, None)` only.
- ~~`PolicyEvaluator.check_access(..., use_cache=False)`~~ or any other per-call cache bypass.
- ~~`PolicyEvaluator.get_policy()` / `.policies`~~. The only policy lookup is the private
  `evaluator._index`.
- ~~roles / mfa / amr / auth_method in `PolicyEvaluator._make_cache_key`~~.
- ~~`parrot.auth.session_pdp`~~ before this task (you CREATE it).
- ~~`navigator_auth.abac.context.ASSURANCE_KEYS`~~ in the installed 0.29.0 (it exists only in newer
  navigator-auth checkouts). Do not import it. Use this module's own `ASSURANCE_CONDITION_KEYS`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/session_pdp.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/unit/auth/test_session_pdp.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Duck-typed: the helpers receive the evaluator, the result and the `EvalContext` as arguments. No
  navigator-auth import in `session_pdp.py`, because the module must load without it (AC9).
- `check_access_fresh` makes three synchronous calls (invalidate, `check_access`, invalidate) with
  no `await` and no I/O between them, so no other coroutine can touch that user's cache entries in
  between.
- Never call `evaluator.invalidate_cache(<falsy>)` for a specific user. A falsy argument clears the
  whole cache. Only the empty-string user component may do that, and on purpose.
- `unmet_assurance_conditions` must return `()` **before** touching `evaluator._index` when the
  result is not allowed or `matched_policy` is not a non-empty `str`. MagicMock results in other
  test suites rely on this.
- Every same-named policy counts, whatever its effect, so the check fails closed. A
  non-`Mapping` `conditions` counts as `{}`.
- Google-style docstrings, full type hints, `logging.getLogger("parrot.auth.session_pdp")`, and
  no `print`.

### References in Codebase
- `packages/ai-parrot/src/parrot/bots/abstract.py:5846-5857`: the FEAT-1001 explicit-branch
  `invalidate → check → invalidate` block this helper generalizes.
- `packages/ai-parrot/tests/unit/bots/test_session_authorized_identity.py:58-65`: the real-PDP
  harness (`setup_pbac` + `AuditLog` stub) to copy for the real-evaluator tests.

---

## Implementation Blueprint

### Steps (in order)
1. Create `session_pdp.py` from the block below. *Why*: signatures and the cache-user derivation
   are fixed by spec §2/§3 and must mirror navigator-auth byte for byte.
2. Fill in `_condition_met` from the rule table in its FILL IN comment (spec §2 Data Models).
   *Why*: this is the security core of `issue:e4a30c5d889b`, so missing or malformed values fail
   closed.
3. Write `test_session_pdp.py` from the Test Specification scaffold, completing every test body.
   *Why*: each rule row and both cache paths need a regression (spec §4 Unit Tests).
4. Run `ruff check --fix` and `black -l 120` on both files, then the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`.

### `packages/ai-parrot/src/parrot/auth/session_pdp.py` (CREATE)
```python
"""Fresh and assurance-aware PDP decisions for ``AbstractBot.session()`` (FEAT-1005).

navigator-auth's ``PolicyEvaluator`` caches decisions under a key that has no roles and no
assurance, and its Rust engine ignores ``conditions.context``. These helpers take a decision that
is never read from or left in that cache, and report the assurance conditions (``mfa``, ``amr``,
``auth_method``) of the winning policy that the request does not satisfy.

Duck-typed on purpose: no navigator-auth import, so this module loads without it.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger("parrot.auth.session_pdp")

ASSURANCE_CONDITION_KEYS: tuple[str, ...] = ("mfa", "amr", "auth_method")
_COLLECTIONS = (list, tuple, set, frozenset)


def evaluator_cache_user(eval_ctx: Any) -> str:
    """User component navigator-auth's PolicyEvaluator puts in its cache key for ``eval_ctx``.

    Mirrors ``PolicyEvaluator.check_access``: ``userinfo["username"]``, else ``userinfo["user_id"]``,
    else ``"anonymous"`` (also for a missing/empty userinfo or an AttributeError/TypeError), as ``str``.

    Args:
        eval_ctx: The navigator-auth ``EvalContext`` about to be evaluated.

    Returns:
        The cache-key user component, ``str``-ed exactly as navigator-auth does.
    """
    try:
        userinfo = eval_ctx.userinfo
        user = userinfo.get("username", userinfo.get("user_id", "anonymous")) if userinfo else "anonymous"
    except (AttributeError, TypeError):
        user = "anonymous"
    return str(user)


def _invalidate(evaluator: Any, user: str) -> None:
    """Drop ``user``'s cached decisions; an empty user component clears the whole cache."""
    if user:
        evaluator.invalidate_cache(user)
    else:
        logger.debug("PDP cache user is empty: clearing the whole evaluator cache")
        evaluator.invalidate_cache()


def check_access_fresh(
    evaluator: Any,
    eval_ctx: Any,
    resource_type: Any,
    resource_name: str,
    action: str,
    *,
    org_id: int,
    client_id: int,
) -> Any:
    """Evaluate one decision that is neither read from nor left in the evaluator's cache.

    Invalidates the user's entries (``evaluator_cache_user``) immediately before ``check_access``
    and, in ``finally``, immediately after; an empty user component clears the whole cache
    instead. No await between the calls.

    Args:
        evaluator: The navigator-auth ``PolicyEvaluator``.
        eval_ctx: The ``EvalContext`` to evaluate.
        resource_type: The navigator-auth ``ResourceType`` member.
        resource_name: The resource name (e.g. the bot name).
        action: The action (e.g. ``"agent:chat"``).
        org_id: Tenant organization id forwarded to ``check_access``.
        client_id: Tenant client id forwarded to ``check_access``.

    Returns:
        The evaluator's result, unchanged.

    Raises:
        Exception: Whatever ``check_access`` or ``invalidate_cache`` raised, after the cleanup.
    """
    user = evaluator_cache_user(eval_ctx)
    _invalidate(evaluator, user)
    try:
        return evaluator.check_access(
            eval_ctx, resource_type, resource_name, action, org_id=org_id, client_id=client_id
        )
    finally:
        _invalidate(evaluator, user)
```
(continued in the next block, same file)

```python
def _condition_met(key: str, expected: Any, actual: Any) -> bool:
    """Whether the context value ``actual`` satisfies the policy's ``expected`` assurance condition.

    Args:
        key: One of ``ASSURANCE_CONDITION_KEYS``.
        expected: The policy's ``conditions[key]`` value.
        actual: ``getattr(eval_ctx, key, None)``.

    Returns:
        ``True`` when satisfied (or when ``expected`` imposes no requirement).
    """
    # FILL IN: implement spec §2 Data Models exactly — bounded by AC4/AC5 (fail closed):
    #   mfa:         truthy expected -> actual is True ; falsy expected -> True (no requirement)
    #   auth_method: str -> actual == expected ; non-empty _COLLECTIONS -> actual in expected ;
    #                None or empty collection -> True ; any other type -> False
    #   amr:         str -> isinstance(actual, _COLLECTIONS) and expected in actual ;
    #                non-empty _COLLECTIONS -> isinstance(actual, _COLLECTIONS) and set(actual) & set(expected) ;
    #                None or empty collection -> True ; any other type -> False
    #   A missing context value (actual is None) never satisfies a requirement.
    raise NotImplementedError


def unmet_assurance_conditions(evaluator: Any, result: Any, eval_ctx: Any) -> tuple[str, ...]:
    """Assurance keys of the policy that allowed ``result`` that ``eval_ctx`` does not satisfy.

    Args:
        evaluator: The navigator-auth ``PolicyEvaluator`` that produced ``result``.
        result: Its ``EvaluationResult``.
        eval_ctx: The ``EvalContext`` that was evaluated.

    Returns:
        ``()`` when ``result.allowed`` is falsy or ``result.matched_policy`` is not a non-empty
        ``str``; otherwise the unmet keys of every policy named ``matched_policy``, in
        ``ASSURANCE_CONDITION_KEYS`` order, without duplicates.

    Raises:
        AttributeError: ``evaluator`` has no ``_index`` (navigator-auth API drift).
    """
    matched = getattr(result, "matched_policy", None)
    if not getattr(result, "allowed", False) or not isinstance(matched, str) or not matched:
        return ()
    policies = [policy for policy in evaluator._index.all() if getattr(policy, "name", None) == matched]
    unmet: list[str] = []
    for key in ASSURANCE_CONDITION_KEYS:
        for policy in policies:
            conditions = getattr(policy, "conditions", None)
            if not isinstance(conditions, Mapping) or key not in conditions:
                continue
            if not _condition_met(key, conditions[key], getattr(eval_ctx, key, None)):
                unmet.append(key)
                break
    return tuple(unmet)
```
**Why this shape**: `evaluator_cache_user` copies navigator-auth's own derivation, so the
invalidation hits exactly the key `check_access` writes. Do not "improve" it (e.g. by stripping
whitespace), because a different string would miss the real entry. The early return before
`evaluator._index` keeps MagicMock results elsewhere harmless. `getattr(eval_ctx, key, None)` is
mandatory: `eval_ctx[key]` always yields `False` (Does NOT Exist).

### `packages/ai-parrot/tests/unit/auth/test_session_pdp.py` (CREATE)
Start from the Test Specification scaffold below. Every test listed there is required.

### FILL IN checklist
- [ ] `session_pdp.py::_condition_met`: the three-key rule table; bounded by spec §2 Data Models, AC4, AC5
- [ ] `test_session_pdp.py`: every test body in the scaffold; bounded by spec §4 Unit Tests

---

## Acceptance Criteria

- [ ] `evaluator_cache_user` returns the same string navigator-auth uses as the key's user
      component, for every userinfo shape in the tests.
- [ ] `check_access_fresh` calls `invalidate_cache(<user>)`, `check_access`, `invalidate_cache(<user>)`
      in that order, still cleans up when `check_access` raises, and clears the whole cache only for
      an empty user component (spec AC2).
- [ ] A real evaluator keeps another user's cached decision across `check_access_fresh` (spec AC2).
- [ ] `unmet_assurance_conditions` implements the spec §2 Data Models table, never touches `_index`
      for a non-allowed or unnamed result, and raises `AttributeError` without `_index` (spec AC4–AC7).
- [ ] A real `EvalContext` with userinfo `mfa: True` satisfies `mfa: true` (spec AC5).
- [ ] `python -c "import parrot.auth.session_pdp"` works, and the module has no top-level navigator-auth
      import (spec AC9).
- [ ] `ruff check` and `black --check -l 120` pass on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/auth/test_session_pdp.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/unit/auth/test_session_pdp.py
"""FEAT-1005 M1 — fresh and assurance-aware PDP helpers (``parrot.auth.session_pdp``)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.abac import pdp as pdp_module
from navigator_auth.abac.context import EvalContext
from navigator_auth.abac.policies.resources import ResourceType

from parrot.auth.pbac import setup_pbac
from parrot.auth.session_pdp import (
    ASSURANCE_CONDITION_KEYS,
    check_access_fresh,
    evaluator_cache_user,
    unmet_assurance_conditions,
)


class _RecordingEvaluator:
    """Records invalidate/check calls in order; ``check_access`` returns ``result`` or raises ``error``."""

    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.calls: list[tuple] = []
        self.result, self.error = result, error

    def invalidate_cache(self, *args: Any) -> None:
        self.calls.append(("invalidate", *args))

    def check_access(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(("check", kwargs.get("org_id"), kwargs.get("client_id")))
        if self.error is not None:
            raise self.error
        return self.result


def _ctx(userinfo: Any) -> SimpleNamespace:
    return SimpleNamespace(userinfo=userinfo)


def _policy(name: str, **conditions: Any) -> SimpleNamespace:
    return SimpleNamespace(name=name, conditions=conditions)


def _evaluator_with(*policies: Any) -> SimpleNamespace:
    return SimpleNamespace(_index=SimpleNamespace(all=lambda: list(policies)))


def _allowed(name: Any) -> SimpleNamespace:
    return SimpleNamespace(allowed=True, matched_policy=name)


def _real_evaluator(tmp_path, monkeypatch, policy_yaml: str) -> tuple[web.Application, Any]:
    (tmp_path / "agent.yaml").write_text(policy_yaml, encoding="utf-8")
    monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)  # no audit I/O; the PDP itself stays real
    app = web.Application()
    _pdp, evaluator, _guardian = setup_pbac(app, policy_dir=str(tmp_path))
    return app, evaluator


def _eval_ctx(app: web.Application, userinfo: dict) -> EvalContext:
    request = make_mocked_request("POST", "/x", app=app)
    return EvalContext(request=request, user=userinfo, userinfo=userinfo, session=None)


@pytest.mark.parametrize(
    ("userinfo", "expected"),
    [
        ({"username": "u", "user_id": 7}, "u"),
        ({"user_id": 7}, "7"),
        ({}, "anonymous"),
        (None, "anonymous"),
        ({"username": None}, "None"),
        ({"username": ""}, ""),
    ],
)
def test_cache_user_mirrors_evaluator(userinfo, expected) -> None:
    assert evaluator_cache_user(_ctx(userinfo)) == expected
    # FILL IN: also an object without ``userinfo`` and a non-mapping userinfo (e.g. a list) -> "anonymous"


def test_fresh_check_invalidates_before_and_after() -> None:
    evaluator = _RecordingEvaluator(result="ok")
    out = check_access_fresh(evaluator, _ctx({"username": "u"}), ResourceType.AGENT, "alpha", "agent:chat",
                             org_id=3, client_id=4)
    assert out == "ok"
    assert evaluator.calls == [("invalidate", "u"), ("check", 3, 4), ("invalidate", "u")]


def test_fresh_check_cleans_up_on_error() -> None:
    ...  # FILL IN: check_access raises RuntimeError -> re-raised; calls end with ("invalidate", "u")


def test_fresh_check_empty_user_clears_all() -> None:
    ...  # FILL IN: userinfo {"username": ""} -> calls == [("invalidate",), ("check", 1, 1), ("invalidate",)]


def test_fresh_check_keeps_other_users_entries(tmp_path, monkeypatch) -> None:
    ...  # FILL IN: real evaluator; check_access for user B (cached), check_access_fresh for user A,
    #     then B again -> get_stats()["cache_hits"] incremented (B's entry survived)


# FILL IN: test_assurance_not_allowed_or_unnamed, test_assurance_mfa_rules, test_assurance_auth_method_rules,
#   test_assurance_amr_rules, test_assurance_same_named_policies, test_assurance_non_assurance_conditions_ignored,
#   test_assurance_missing_index_raises, test_assurance_reads_attribute_not_item — one per spec §4 row.
#   test_assurance_not_allowed_or_unnamed must use an evaluator whose ``_index`` access raises, proving it is
#   not touched. test_assurance_reads_attribute_not_item uses ``_real_evaluator`` + ``_eval_ctx`` with the spec's
#   ALLOW_MFA_ONLY YAML and asserts check_access allows, then unmet_assurance_conditions(...) == () for
#   userinfo mfa=True and == ("mfa",) without it.
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`
   (`parrot sdd worktree ensure --slug bots-abstract-fixes-4 --feature-id FEAT-1005`).
2. **Read the spec** at the path listed above, especially §2 Overview and §2 Data Models.
3. **Check dependencies**: none.
4. **Verify the Codebase Contract** before writing any code (`grep` the installed navigator-auth
   under `.venv/lib/python3.12/site-packages/navigator_auth/`).
5. **Update status** in `sdd/tasks/index/bots-abstract-fixes-4.json` to `"in-progress"` and commit
   only that file.
6. **Implement** from the blueprint and complete every `# FILL IN:`.
7. **Verify** with the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`; never `uv sync`).
8. **Commit the code**, staging only the two files above.
9. **Close the task** with `parrot sdd task close TASK-6311 bots-abstract-fixes-4 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6311
- Feature: bots-abstract-fixes-4
- Implementation SHA: 93d7e8c4bd81ac580dbde69e99a13a014f12a970
- Closed at (UTC): 2026-12-10T00:01:01+00:00
- Fix commits: 93d7e8c4bd81ac580dbde69e99a13a014f12a970

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_correction | Assurance comparisons now use equality: unhashable values are reported unmet instead of raising TypeError, and a missing value never satisfies a [null] condition. Feedback coder-feedback:bc0c132ff6b113af57dc1d82. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 339.1s · Tokens: 2611209 in / 11009 out |
| verification | merge-tier validation green at 93d7e8c4bd: 23 passed |
