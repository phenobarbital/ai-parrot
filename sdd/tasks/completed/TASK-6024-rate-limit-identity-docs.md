# TASK-6024: Documentation — wiki/bots/agent-talk-rate-limiting.md identity precedence

**Feature**: FEAT-959 — AgentTalk rate-limit identity precedence fixes
**Spec**: `sdd/specs/handlers-agent-rate-limit-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:505ba5bfc33e`

---

## Context

The spec's `docs.policy` is `required` for `wiki/bots/agent-talk-rate-limiting.md`. Spec §2 asks for one sentence in
the existing "Identity is server-owned" gotcha. It records the precedence that TASK-6023 implements: a host scope
resolver is authoritative, `sub` is a fallback only without session identity, and only the configured ID claim is
compared with the session identity.

---

## Scope

- Add one sentence (two at most) to the `- **Identity is server-owned.**` bullet of
  `wiki/bots/agent-talk-rate-limiting.md`.
- Keep every phrase the FEAT-953 documentation-contract test asserts (`Identity is server-owned`, `Retry-After`, the
  config table rows, the `ref:` links…) byte-identical.

**NOT in scope**: any code or test change (TASK-6023), other wiki pages, restructuring the page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/agent-talk-rate-limiting.md` | MODIFY | One precedence sentence in the identity gotcha |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — documentation only.

### Existing Signatures to Use
```text
wiki/bots/agent-talk-rate-limiting.md:145 — "- **Identity is server-owned.** The user comes from the installed scope
resolver, the session, or an already validated" (occurrences: 1)
wiki/bots/agent-talk-rate-limiting.md:149 — bullet ends "...is distinct\n  from a tenant named `global`."
packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py:233 — test_agent_talk_rate_limit_documentation_contract
asserts required phrases and runs `parrot sdd techwiki check --spec sdd/specs/agent-talk-ratelimit.spec.md`.
```

### Does NOT Exist
- ~~A separate FEAT-959 wiki page~~ — the spec amends the existing FEAT-953 page only.
- ~~A `## Identity precedence` section~~ — do not add a section; extend the existing bullet.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/agent-talk-rate-limiting.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Wrap at the page's existing ~120-column line width with the two-space continuation indent used by the bullets.
- Do not change wording the documentation-contract test greps for.

---

## Implementation Blueprint

### Steps (in order)
1. Append the precedence sentence to the end of the "Identity is server-owned" bullet — *why*: spec §2 requires it
   and the behavior is otherwise undocumented.
2. Run the Validation Commands — *why*: the doc-contract test also runs the techwiki gate.

### `wiki/bots/agent-talk-rate-limiting.md` (MODIFY)
```markdown
# occurrences: 1 (verified: grep -c -- '- \*\*Identity is server-owned.\*\*' wiki/bots/agent-talk-rate-limiting.md)
# AFTER — append to the bullet that starts `- **Identity is server-owned.**` (verified: wiki/bots/agent-talk-rate-limiting.md:145),
# after its last sentence "...is distinct from a tenant named `global`." (line 149):
  An installed scope resolver alone decides the principal, so token claims are never consulted on that path. Without
  one, a session identity wins, a validated token's `sub` is used only when no session identity exists, and only the
  configured ID claim (`AUTH_USERID_ATTRIBUTE`) can conflict with the session and cause a 401.
```
**Why**: Records spec §2's precedence where operators look for identity rules, with no new section.

### FILL IN checklist
- [ ] Sentence placed inside the existing bullet with matching indentation; required phrases untouched.

---

## Acceptance Criteria

- [ ] The identity gotcha states resolver authority, `sub` as no-session fallback, configured-claim-only conflicts.
- [ ] `parrot sdd techwiki check --spec sdd/specs/handlers-agent-rate-limit-fixes.spec.md --root .` passes.
- [ ] The documentation-contract test passes.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py::test_agent_talk_rate_limit_documentation_contract -q`

---

## Test Specification

No new tests: the existing documentation-contract test and the techwiki gate cover the page.

---

## Agent Instructions

1. Work in `feat-FEAT-959-handlers-agent-rate-limit-fixes`, never on `dev`.
2. Edit only the listed page, run the Validation Commands, commit, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed by**: agent:sdd-fix:0b572177 (Claude Opus 5.5, /sdd-fix session)
**Date**: 2026-12-04
**Notes**: Appended the precedence sentence to the existing "Identity is server-owned" gotcha (no new section;
required phrases untouched). The documentation-contract test passed (1 passed) and
`parrot sdd techwiki check --spec sdd/specs/handlers-agent-rate-limit-fixes.spec.md` reported `Docs: required — ok`.

**Deviations from spec**: none
