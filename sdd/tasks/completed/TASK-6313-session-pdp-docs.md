# TASK-6313: Documentation — wiki/security/pbac-guardrails.md (fresh and assurance-aware session checks)

**Feature**: FEAT-1005 — Fresh and assurance-aware PDP decisions in AbstractBot.session()
**Spec**: `sdd/specs/bots-abstract-fixes-4.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6312
**Assigned-to**: unassigned

---

## Context

Implements spec Module 3 and §10 of FEAT-1005. `wiki/security/pbac-guardrails.md`, section
"Agent-session check and host-authorized identity (FEAT-975)", currently says:

- only the explicit branch invalidates the cache;
- MFA is not enforced on either branch;
- the default branch keeps its roles-cache gap.

After TASK-6311 and TASK-6312 none of that is true. This task brings the page in line and adds a
content test so the claims cannot silently regress.

---

## Scope

**Ladder**: R6 · reuses `wiki/security/pbac-guardrails.md:103` section "Agent-session check and host-authorized identity (FEAT-975)" · est. — LOC (prose)

- Replace the explicit-only cache bullet (`:132`) with a bullet that covers both branches.
- Add a `### Assurance conditions` subsection (before `### Fail modes`) with the spec §2 Data Models
  rule table.
- Add two Fail-modes rows.
- Rewrite `### Known limitations`.
- Create `packages/ai-parrot/tests/docs/test_session_pdp_docs.py`.

**NOT in scope**: any code change; other wiki pages; the other `check_access` callers' behaviour
(only mention that they keep both gaps).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/security/pbac-guardrails.md` | MODIFY | Session-check section update |
| `packages/ai-parrot/tests/docs/test_session_pdp_docs.py` | CREATE | Content test |

---

## Codebase Contract (Anti-Hallucination)

> Verified on `origin/dev` `1d3891abc1`.

### Verified Imports
```python
# test only
from pathlib import Path
import pytest
```

### Existing Signatures to Use
```text
wiki/security/pbac-guardrails.md
  :103  ## Agent-session check and host-authorized identity (FEAT-975)
  :132  - the user's cached decisions are invalidated right before the check (`invalidate_cache(username)`):
  :133    navigator-auth's cache key has no roles, so a revoked role would otherwise be served from cache;
  :138  ### Fail modes              (a | Situation | Result | table follows)
  :149  ### Known limitations
  :151  - **No MFA/assurance enforcement on either branch.** The evaluator never forwards `mfa`/`amr`/
  :152    `auth_method` to the engine and drops non-environment conditions, so a policy with a
  :153    `conditions.context.mfa` rule is not enforced. Pre-existing; a navigator-auth follow-up.
  :154  - The default (`None`) branch keeps its roles-cache gap and default-tenant evaluation.

packages/ai-parrot/tests/docs/test_cli_connections_docs.py   # pattern: ROOT = Path(__file__).resolve().parents[4]
```

Symbols the page documents: `parrot.auth.session_pdp.check_access_fresh`,
`parrot.auth.session_pdp.unmet_assurance_conditions` and `ASSURANCE_CONDITION_KEYS` (TASK-6311),
and the `AbstractBot.session()` behaviour (TASK-6312).

### Does NOT Exist
- ~~`packages/ai-parrot/tests/docs/__init__.py`~~. The docs tests are rootdir modules, so use no
  relative imports.
- ~~a navigator-auth fix~~ for the cache key or context conditions. The page must still say the
  root fix is upstream.
- ~~MFA enforcement in the other `check_access` callers~~ (agent_guard, resolver, dataplane/dataset
  guards, server handlers). Do not claim it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/security/pbac-guardrails.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/docs/test_session_pdp_docs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the page's existing style: second-level section, `###` subsections, pipe tables, backticked
  identifiers, ~100-column wrap.
- State behaviour, not history. Cite FEAT-1005 once in the section text, as the page does for
  FEAT-975.
- The content test checks headings and the two removed lines. It does not snapshot prose.

---

## Implementation Blueprint

### Steps (in order)
1. Replace lines 132–133 (the cache bullet). *Why*: both branches now evaluate fresh.
2. Insert `### Assurance conditions` above `### Fail modes`. *Why*: operators need the exact rules
   to write `mfa`/`amr`/`auth_method` policies.
3. Add the two Fail-modes rows. *Why*: unmet assurance is a new 401 path, and inspection errors
   reuse the evaluator-error modes.
4. Rewrite Known limitations. *Why*: the two old limitations are fixed, and three narrower ones
   replace them.
5. Write the content test and run it.

### `wiki/security/pbac-guardrails.md` (MODIFY): cache bullet
```markdown
<!-- occurrences: 1 (verified: grep -c "the user's cached decisions are invalidated right before the check" wiki/security/pbac-guardrails.md) -->
<!-- REPLACE lines 132-133 (that bullet and its continuation line) — note it sits in the explicit-identity bullet list,
     so FILL IN: either keep a one-line bullet there pointing to the new paragraph below, or move the text into a
     paragraph right after the list — bounded by spec §10 ("covers both branches") -->
- the check is **fresh** on both branches (FEAT-1005): `check_access_fresh` drops the user's cached
  decisions right before and right after `check_access`, because navigator-auth's cache key has no
  roles; a user component of `""` clears the whole cache;
```

### `wiki/security/pbac-guardrails.md` (MODIFY): assurance subsection
```markdown
<!-- occurrences: 1 (verified: grep -c '### Fail modes' wiki/security/pbac-guardrails.md) -->
<!-- BEFORE — insert above `### Fail modes` (verified: pbac-guardrails.md:138) -->
### Assurance conditions

navigator-auth's engine ignores `conditions.context`. `session()` therefore checks the **winning**
allow policy itself (`unmet_assurance_conditions`): an unmet `mfa`, `amr` or `auth_method`
condition turns the allow into `web.HTTPUnauthorized` (reason `Access denied to agent '<name>'`; the
policy and keys are logged at INFO).

<!-- FILL IN: the spec §2 Data Models table (Key | Condition value | Satisfied when), verbatim rules -->

Context values are read as attributes (`eval_ctx.mfa`); `eval_ctx["mfa"]` is always `False` on
navigator-auth's `EvalContext`. Explicit identities carry no assurance and never satisfy one.
```

### `wiki/security/pbac-guardrails.md` (MODIFY): Fail modes rows + Known limitations
```markdown
<!-- occurrences: 1 (verified: grep -c '### Known limitations' wiki/security/pbac-guardrails.md) -->
<!-- APPEND to the Fail modes table (its last row is "| Identity is not a `PermissionContext` | `TypeError` on entry |"): -->
| Winning allow policy has an unmet assurance condition | `web.HTTPUnauthorized` |
| Assurance inspection error | same as an evaluator error for that branch |

<!-- REPLACE the two bullets under `### Known limitations` (lines 151-154) with: -->
- An unmet assurance condition on the winning policy denies; it does not fall through to a
  lower-priority policy (only navigator-auth's engine could re-evaluate without it).
- Context conditions other than `mfa`/`amr`/`auth_method` are still not enforced.
- The other `check_access` callers (agent guard, resolver, data-plane/dataset guards, server
  handlers) keep navigator-auth's roles-cache and assurance gaps; the root fix belongs in
  navigator-auth.
<!-- FILL IN: keep "default-tenant evaluation" out — FEAT-1001 already fixed it; check the paragraph above the
     Fail modes table still says nothing that contradicts the fresh check -->
```

### `packages/ai-parrot/tests/docs/test_session_pdp_docs.py` (CREATE)
```python
"""FEAT-1005 AC10: the PBAC wiki page documents fresh and assurance-aware session checks."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
PAGE = ROOT / "wiki/security/pbac-guardrails.md"


@pytest.mark.parametrize("text", ["### Assurance conditions", "check_access_fresh", "unmet_assurance_conditions"])
def test_session_pdp_docs_present(text: str) -> None:
    """The page carries the new subsection and names both helpers."""
    assert text in PAGE.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    [
        "No MFA/assurance enforcement on either branch.",
        "branch keeps its roles-cache gap",
    ],
)
def test_session_pdp_docs_limitations_removed(text: str) -> None:
    """The two limitations FEAT-1005 fixes are no longer listed."""
    assert text not in PAGE.read_text(encoding="utf-8")
```
**Why**: the parametrized strings are the claims spec AC10 requires. Prose may change, but these
strings anchor the fix.

### FILL IN checklist
- [ ] cache bullet placement; bounded by spec §10
- [ ] the Data Models table in the wiki; bounded by spec §2 Data Models (rules verbatim)
- [ ] Known limitations consistency check; bounded by spec §10

---

## Acceptance Criteria

- [ ] The page documents fresh evaluation on both branches, the assurance rules, the two new
      Fail-modes rows and the three new limitations (spec AC10).
- [ ] "No MFA/assurance enforcement on either branch." and the roles-cache-gap line are gone.
- [ ] `parrot sdd techwiki check --spec sdd/specs/bots-abstract-fixes-4.spec.md --root .` passes.
- [ ] `ruff check` and `black --check -l 120` pass on the test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/docs/test_session_pdp_docs.py -q`

---

## Test Specification

The `test_session_pdp_docs.py` block above is the complete test, so write it verbatim.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`.
2. **Read the spec**: §2 Data Models, §10.
3. **Check dependencies**: TASK-6312 must be `"done"`.
4. **Verify the Codebase Contract**: re-run each `grep -c` (a count of `0` means stop and report).
5. **Update status** to `"in-progress"` and commit only the index file.
6. **Implement** from the blueprint and complete every `FILL IN`.
7. **Verify** with the Validation Commands and `parrot sdd techwiki check`.
8. **Commit**, staging only the two files above.
9. **Close the task** with `parrot sdd task close TASK-6313 bots-abstract-fixes-4 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6313
- Feature: bots-abstract-fixes-4
- Implementation SHA: dfa4b22ccf869929410bb3c96f19ea3d816519f7
- Closed at (UTC): 2026-12-10T00:32:04+00:00
- Fix commits: dfa4b22ccf869929410bb3c96f19ea3d816519f7

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_correction | Removed duplicated bullets, restored the AgentTalk hook heading, fixed a table cell. Feedback coder-feedback:107c81d29a9959a87ff7d7ba. |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 85.8s · Tokens: 1310407 in / 4610 out |
| verification | 5 docs tests passed; techwiki check ok; merge-tier validation green |
