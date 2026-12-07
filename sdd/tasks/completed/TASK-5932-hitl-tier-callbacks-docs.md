# TASK-5932: Documentation — `wiki/integrations/hitl-tier-callbacks.md`

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5931
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 and frontmatter `docs.policy: required` (pages: `wiki/integrations/hitl-tier-callbacks.md`;
api_modules: `parrot.human.models`, `parrot.human.events`, `parrot.human.approval`, `parrot.human.bootstrap`,
`parrot.human.actions.notify`). The page is the user guide for everything this feature adds, with the rewritten
`ExpenseApprovalAgent` as the worked example. It runs last because it documents symbols created by every other task.

---

## Scope

**Ladder**: R7 · reuses the sibling page `wiki/integrations/hitl-teams-channel.md` (exists) and the template `sdd/templates/techwiki-page.md` · est. ~120 lines

- Create the page from `sdd/templates/techwiki-page.md` (sections Purpose, Public API, Configuration & Parameters,
  Usage Examples, Gotchas, Related).
- Append `test_hitl_tier_callbacks_docs_page` to `tests/human/test_tier_callbacks.py`.

**NOT in scope**: editing other wiki pages or `wiki/_index.yaml` (it lists sections only, not pages).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/hitl-tier-callbacks.md` | CREATE | the user guide |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | append `test_hitl_tier_callbacks_docs_page` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# test only — standard library:
from pathlib import Path
import re
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md                  — frontmatter `title:` + `summary:`; six H2 sections (verified, 38 lines)
wiki/integrations/hitl-teams-channel.md         — sibling page; frontmatter `title: "Teams HITL Channel Setup Guide (FEAT 205)"`
wiki/integrations/hitl-confirmation.md          — sibling page (FEAT 235)
Public symbols to document (created by this feature):
  parrot.human.events:   HitlTierEvent, TierCallback, TierEventKind                    (TASK-5920)
  parrot.human.models:   EscalationTier.on_event, EscalationPolicy.on_event, EscalationTier.interact,
                         EscalationTier.notify, EscalationPolicy.build, DEFAULT_INTERACT_TIMEOUT   (TASK-5921)
  parrot.human.actions.notify: NotifyConfig, NotifyAction(notify_cfg=NotifyConfig | dict)  (TASK-5922)
  parrot.auth.session_identity: resolve_session_email                                   (TASK-5923)
  parrot.human.manager:  register_policy(policy, *, notify=None)                         (TASK-5924)
  parrot.human.approval: HumanApprovalTool                                              (TASK-5929)
  parrot.human.bootstrap: setup_hitl_policy                                             (TASK-5930)
Worked example: agents/expense_approval.py                                             (TASK-5931)
```

### Does NOT Exist
- ~~a hyphen in the frontmatter `title`~~ — `page_name()` rejects it and one bad title drops every authored page from
  the techwiki bundle; write the FEAT id as `(FEAT 940)` (the H1 may keep `FEAT-940`)
- ~~`ref:` links to classes or functions~~ — `ref:` names a **module** (`ref:parrot.human.approval`), never a class
- ~~a page entry in `wiki/_index.yaml`~~ — the index orders sections only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/integrations/hitl-tier-callbacks.md", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Content the page must carry (spec §3 M10 responsibility)
- **Callbacks**: tier `on_event` wins over policy `on_event`; async only (sync ⇒ `ValueError`); never serialized;
  run detached — a slow or raising callback never changes or delays the result (errors logged).
- **Event kinds** table: the ten kinds and when each fires (spec §7 "Event mapping"); `approved` / `rejected` only for
  literal boolean APPROVAL outcomes.
- **Builders**: `EscalationTier.interact` (300 s default; the field default stays 3600), `EscalationTier.notify`,
  `EscalationPolicy.build` (levels 1..n, stable `policy_id` from the name).
- **Multi-worker rule**: register the same policy (same name ⇒ same id) in every worker; a random-id policy with a
  callback logs a warning; an unregistered policy in the handling worker means no callback.
- **`NotifyConfig`**: env vars `HITL_NOTIFY_PROVIDER`, `HITL_SMTP_HOST`, `HITL_SMTP_PORT`, `HITL_SMTP_USERNAME`,
  `HITL_SMTP_PASSWORD`, `HITL_SMTP_FROM`, `HITL_SMTP_STARTTLS`, `HITL_SMTP_SSL`; per policy via
  `register_policy(policy, notify=cfg)`; kept in memory only (may hold credentials).
- **Requester confirmation**: email from the authenticated session (`current_context()` + `resolve_session_email`),
  never from a tool argument; final notice texts and the `approved_message` / `rejected_message` /
  `conflict_message` tier-metadata overrides.
- **`HumanApprovalTool`** and **`setup_hitl_policy`**: BLOCK vs SUSPEND, manager binding (bind-time capture; replacing
  the global default does not reroute), actionable error strings.
- **Gotchas**: conflicting votes (neutral notice, `[no-response]`), terminal ownership (first result wins, Redis SET NX
  with 24 h TTL; at-most-once scheduling, no exactly-once delivery), chain ending on the NOTIFY tier, SUSPEND timers
  live in the creating worker, callbacks see approver identity and question text.
- **Worked example**: the policy and `configure` of `agents/expense_approval.py`, condensed.

---

## Implementation Blueprint

### Steps (in order)
1. Write the page from the skeleton below — *why*: AC26 and the docs policy.
2. Append the test — *why*: spec §4 M10 row.
3. Run `parrot sdd techwiki check` — *why*: the docs gate.

### `wiki/integrations/hitl-tier-callbacks.md` (CREATE)
````markdown
---
title: "HITL Tier Callbacks and Requester Confirmation (FEAT 940)"
summary: Per-tier async callbacks, decision events, requester confirmation and one-call multi-tier HITL setup.
---

# HITL Tier Callbacks and Requester Confirmation (FEAT-940)

## Purpose

<!-- FILL IN: 1-2 paragraphs — what a multi-tier HITL agent can now do (callbacks per tier, the requester is told
     the outcome, compact definition) and when to use it — bounded by "Content the page must carry" -->

## Public API

- [`HitlTierEvent`, `TierCallback`](ref:parrot.human.events) — the event a callback receives and its type
- [`EscalationTier.interact`, `EscalationTier.notify`, `EscalationPolicy.build`](ref:parrot.human.models) — builders
- [`NotifyConfig`](ref:parrot.human.actions.notify) — ready-made async-notify configuration
- [`HumanApprovalTool`](ref:parrot.human.approval) — policy-bound approval tool (BLOCK / SUSPEND)
- [`setup_hitl_policy`](ref:parrot.human.bootstrap) — one-call wiring of channel, notify config, policy and tools

## Configuration & Parameters

<!-- FILL IN: event-kind table (ten rows); builder defaults; NotifyConfig env vars; register_policy(notify=);
     notice texts and overrides; multi-worker rule — bounded by "Content the page must carry" -->

## Usage Examples

```python
# FILL IN: condensed agents/expense_approval.py — audit callback, build_expense_policy(), the two
#   HumanApprovalTool instances and configure() calling setup_hitl_policy(...)
```

## Gotchas

<!-- FILL IN: the Gotchas bullets listed in "Content the page must carry" -->

## Related

- [Teams HITL Channel Setup Guide](hitl-teams-channel.md) — the Teams channel the interactive tiers and the requester notice use
- [HITL Tool Call Confirmation](hitl-confirmation.md) — another HITL entry point
````

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (MODIFY — append at the end of the file)
```python
_REPO_ROOT_FOR_DOCS = Path(__file__).resolve().parents[4]
_DOCS_PAGE = _REPO_ROOT_FOR_DOCS / "wiki" / "integrations" / "hitl-tier-callbacks.md"


def test_hitl_tier_callbacks_docs_page() -> None:
    """The FEAT-940 wiki page exists, has a hyphen-free title and names the public symbols."""
    assert _DOCS_PAGE.is_file()
    text = _DOCS_PAGE.read_text(encoding="utf-8")
    # FILL IN: parse the frontmatter `title:` line (re.search(r'^title:\s*"?([^"\n]+)"?', text, re.M)) and assert
    #   "-" not in it; assert each of HitlTierEvent, TierCallback, EscalationTier.interact, EscalationTier.notify,
    #   EscalationPolicy.build, NotifyConfig, HumanApprovalTool, setup_hitl_policy occurs in text — bounded by spec §4 M10
```
Add `from pathlib import Path` and `import re` to the file's imports if they are not already there (re-grep first).

### FILL IN checklist
- [ ] Purpose, Configuration & Parameters, Usage Examples, Gotchas — bounded by "Content the page must carry"
- [ ] the docs test assertions — bounded by spec §4 M10

---

## Acceptance Criteria

- [ ] AC26: `wiki/integrations/hitl-tier-callbacks.md` exists and `parrot sdd techwiki check --spec sdd/specs/hitl-interaction-actions-callbacks.spec.md --root .` passes (docs gate; run it by hand — it is not a registered test runner, so it is not a Validation Command)
- [ ] frontmatter `title` has no hyphen; every `ref:` names a module from the spec's `docs.api_modules`
- [ ] the page names the public symbols of M1, M2, M4, M6 and M7

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py::test_hitl_tier_callbacks_docs_page -q`

---

## Test Specification

See the test block above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 10, frontmatter `docs`) and check `Depends-on` in the per-spec index.
3. Read the final code of the documented modules in the worktree — document what exists, not what the spec planned.
4. Mark the task `in-progress`, write the page and the test, complete every `FILL IN`.
5. Run the Validation Commands (pytest with `PYTHONPATH=packages/ai-parrot/src`), then the docs gate from AC26.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5932 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note


- Task: TASK-5932
- Feature: hitl-interaction-actions-callbacks
- Implementation SHA: de193dce22c1433a03a02e482eedce508f7a4af5
- Closed at (UTC): 2026-12-03T01:00:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 2325s · Tokens: n/a |
| validation | merge tier 8be53e1d:TASK-5932:merge outcome=completed, 24 passed; AC26 techwiki check ok |
