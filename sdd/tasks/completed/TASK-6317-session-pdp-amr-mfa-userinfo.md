# TASK-6317: Assurance values from the session userinfo — satisfiable `amr`, raw `mfa` check

**Feature**: FEAT-1005 — Fresh and assurance-aware PDP decisions in AbstractBot.session()
**Spec**: `sdd/specs/bots-abstract-fixes-4.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6311, TASK-6312, TASK-6313, TASK-6318
**Assigned-to**: unassigned
**Discovered-from**: `issue:c7ef827ec5ab`
**Discovered-from**: `issue:5034f4ec9cea`
**Discovered-from**: `issue:502979e1efe0`

---

## Context

Follow-up to the FEAT-1005 feature review (`/sdd-fix issue:c7ef827ec5ab`). Two defects in
`parrot.auth.session_pdp.unmet_assurance_conditions` come from how navigator-auth 0.29.0 builds its
`EvalContext`:

- `issue:c7ef827ec5ab` (major): the context has no `amr` attribute, so `getattr(eval_ctx, "amr", None)`
  is always `None` and an allow policy with an `amr` condition denies every user.
- `issue:5034f4ec9cea` (minor, vulnerability): the context stores `bool(userinfo["mfa"])`, so a session
  `mfa` of `"false"` or `1` reads as `True` and satisfies `mfa: true`.

`issue:502979e1efe0` (the two `# shortcut:` markers) was fixed on this branch by `8fe081bacc`; this
task only pins them with a test.

---

## Scope

- `session_pdp.py`: read the request's assurance value through a helper. `amr` falls back to the
  session userinfo; `mfa` is compared against the raw userinfo entry when there is one.
- Unit tests against a real `EvalContext`, session-level tests through `AbstractBot.session()`.
- Amend spec §2 Data Models and AC5; update the wiki page's assurance section and limitations.

**NOT in scope**: `bots/abstract.py`; navigator-auth; an `auth_method` fallback (the context already
carries it unchanged); letting explicit identities satisfy an assurance condition.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_pdp.py` | MODIFY | `_userinfo_entry`, `_context_value`; use it in `unmet_assurance_conditions` |
| `packages/ai-parrot/tests/unit/auth/test_session_pdp.py` | MODIFY | `amr`/`mfa` userinfo rules, shortcut-marker test |
| `packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py` | MODIFY | session-level `amr` and raw-`mfa` tests |
| `sdd/specs/bots-abstract-fixes-4.spec.md` | MODIFY | §2 amendment, AC5, revision history |
| `wiki/security/pbac-guardrails.md` | MODIFY | assurance section, known limitations |

---

## Codebase Contract (Anti-Hallucination)

> Verified on the feature branch at `ffef6dbbbc`.

### Verified Imports
```python
from navigator_auth.abac.context import EvalContext            # tests only
from navigator_auth.abac.policies.resources import ResourceType  # tests only
from parrot.auth.session_pdp import check_access_fresh, unmet_assurance_conditions
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/session_pdp.py
def _condition_met(key: str, expected: Any, actual: Any) -> bool: ...
def unmet_assurance_conditions(evaluator: Any, result: Any, eval_ctx: Any) -> tuple[str, ...]: ...

# navigator_auth/abac/context.py (0.29.0, installed)
#   store["auth_method"] = userinfo.get("auth_method"); store["mfa"] = bool(userinfo.get("mfa", False))
#   store["userinfo"] = userinfo; no "amr" key
# packages/ai-parrot/src/parrot/auth/permission.py
#   permission_userinfo() keys: username, user_id, tenant_id, groups, roles, programs (no assurance keys)
```

### Does NOT Exist
- ~~`EvalContext.amr`~~ (navigator-auth 0.29.0).
- ~~An `mfa`/`amr`/`auth_method` entry in `permission_userinfo()`~~: explicit identities carry none.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/session_pdp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/auth/test_session_pdp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py", "action": "MODIFY"},
    {"path": "sdd/specs/bots-abstract-fixes-4.spec.md", "action": "MODIFY"},
    {"path": "wiki/security/pbac-guardrails.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Fail closed: a userinfo `amr` that is not a list/tuple/set/frozenset is unmet; a userinfo `mfa`
  entry that is not the boolean `True` is unmet.
- The userinfo never grants `mfa` the context attribute does not: the raw check only applies when
  the attribute is already `True`.
- An `amr` attribute that is set on the context wins over the userinfo, so a future navigator-auth
  that exposes `amr` takes over without a change here.
- The module stays duck-typed: no navigator-auth import.

---

## Implementation Blueprint

`_userinfo_entry(eval_ctx, key) -> (present, value)` reads `eval_ctx.userinfo` as a mapping or an
attribute object. `_context_value(eval_ctx, key)` returns `getattr(eval_ctx, key, None)`, except:
`amr` with a `None` attribute returns the userinfo entry; `mfa` with a `True` attribute returns the
raw userinfo entry when present. `unmet_assurance_conditions` passes `_context_value(eval_ctx, key)`
to `_condition_met`.

---

## Acceptance Criteria

- [ ] A real `EvalContext` whose userinfo `amr` shares a method with the policy's `amr` condition is
      allowed through `session()`; a non-matching, missing or bare-string `amr` is a 401.
- [ ] A session `mfa` of `"false"`, `"true"` or `1` does not satisfy `mfa: true`; `True` does.
- [ ] Explicit identities still never satisfy `mfa` or `amr`.
- [ ] Both `# shortcut:` markers are present in `session_pdp.py`.
- [ ] The feature's five contract test files pass; `ruff check` and `black --check -l 120` are clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/auth/test_session_pdp.py packages/ai-parrot/tests/unit/bots/test_session_pdp_hardening.py -q`

---

## Test Specification

Unit (`test_session_pdp.py`): `test_assurance_amr_read_from_session_userinfo`,
`test_assurance_amr_userinfo_fallback_rules`, `test_assurance_mfa_needs_literal_true_in_userinfo`,
`test_assurance_mfa_raw_userinfo_rules`, `test_shortcut_markers_present`.
Session level (`test_session_pdp_hardening.py`): `test_http_amr_condition`,
`test_http_mfa_needs_literal_true`, `test_explicit_identity_never_satisfies_amr`.

---

## Agent Instructions

Work in the feature worktree, verify the Codebase Contract, implement, run the Validation Commands,
commit only the files above, then close with `scripts/sdd/close_task.sh TASK-6317 bots-abstract-fixes-4 verified`.

---

## Completion Note

- Task: TASK-6317
- Feature: bots-abstract-fixes-4
- Implementation SHA: 5a038a378941
- Closed at (UTC): 2026-12-10T00:47:34+00:00
- Fix commits: fa23cd90b3 (review fixes)
- Resolves: issue:c7ef827ec5ab (amr never satisfiable), issue:5034f4ec9cea (string mfa satisfies mfa: true)
- issue:502979e1efe0 (shortcut markers) was fixed by 8fe081bacc on this branch; this task adds the test that pins them.

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_correction | Independent read-only review (Claude sdd-secondopinion; no codex run): 2 low + 2 nit findings, all adopted. Userinfo lookup never raises and reads a non-dict mapping by attribute; the explicit-identity test carries amr/mfa in metadata; the positive amr session test rules out a fail-open. |
| verification | 141 tests of the feature test contract passed at the rebased tip; ruff and black clean; techwiki check ok; new tests fail against the unfixed source (15 failures) |

Design note: the spec's AC5 was amended (spec v0.2). `amr` is read from the session userinfo because
navigator-auth 0.29.0's `EvalContext` has no such attribute; an attribute, once navigator-auth sets
one, wins. A session `mfa` stored as `1` or `"true"` no longer satisfies `mfa: true`; navigator-auth's
own backends store a boolean.
