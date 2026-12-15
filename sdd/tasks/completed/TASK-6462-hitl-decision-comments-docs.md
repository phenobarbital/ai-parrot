# TASK-6462: Documentation — hitl-decision-comments, hitl-teams-channel, hitl-audit

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6266 (done), TASK-6459, TASK-6460, TASK-6461
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 9** and §10 (`docs.policy: required`); AC27. Documents the final behaviour of the whole
feature (phase 1: TASK-6266–6270; phase 2: TASK-6459–6461) for operators and consumers, including the
migration away from the consumer's `billing_reason` wrapper (GitHub issue #2320 follow-up,
navigator-agent-server#30), which monkey-patches `channel._renderer` and `channel.on_turn`.

Runs last: it documents symbols and behaviour created by TASK-6459 (`attach_comment`, evidence keys,
notice), TASK-6460 (Teams inputs, texts, resolved reason) and TASK-6461 (Telegram prompt/Skip/hold).

---

## Scope

**Ladder**: R7 · reuses `wiki/integrations/hitl-teams-channel.md`, `wiki/integrations/hitl-audit.md` (existing pages) · est. docs

- **Create** `wiki/integrations/hitl-decision-comments.md` from `sdd/templates/techwiki-page.md`:
  modes (`none | optional | required_on_reject | required`, per-option `comment` for SINGLE_CHOICE),
  enforcement (`soft` / `strict`, `HitlCommentRequired`), per-channel UX (Teams, Web payload + 422, Telegram
  prompt/Skip/hold, CLI), configuration surface (`HumanInteraction` fields, `HumanApprovalTool` ctor args,
  `HumanTool` LLM args), tool outputs (compat shapes, ` Motivo:` suffix), `on_event` fields
  (`HitlTierEvent.comment/comment_missing/comments`, `commented` kind), amendment (`attach_comment`,
  evidence-only), originator notice (`notify_comment`, `{comment}` placeholder), limits (1000 chars, 500
  display cut), Gotchas (Telegram in-memory state, old Teams clients, escalate ignores comments), and a
  **Migration** section: replacing the `billing_reason` renderer/on_turn wrappers with
  `comment_mode="required_on_reject"` + reading `HitlTierEvent.comment`.
- **Update** `wiki/integrations/hitl-teams-channel.md`: a "Decision comments" section (inputs per mode,
  ShowCard reject with `reject_comment`, new `DEFAULT_TEXTS` keys and how to override them, strict refusal
  reply, "Reason: …" on resolved cards) + a link to the new page under "Related".
- **Update** `wiki/integrations/hitl-audit.md`: the `comment` / `comment_missing` / `comment_truncated`
  detail keys on response events (`reason` stays for machine causes) and the amendment semantics of
  `hitl.response.commented` (its catalogue row already exists at line 425 — extend it, do not duplicate it:
  `test_hitl_audit_documentation_contract` reads that table).

**NOT in scope**: code changes; the external web frontend docs (consumer-owned, spec Non-Goal); opening the
consumer issue (done after merge by the human, §8 Q2).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/hitl-decision-comments.md` | CREATE | feature page |
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | "Decision comments" section + Related link |
| `wiki/integrations/hitl-audit.md` | MODIFY | detail keys + `hitl.response.commented` semantics |

---

## Codebase Contract (Anti-Hallucination)

Verified at `dev` @ `c2cca21c36`.

### Verified Imports
```python
# Documented public API (use `ref:<defining_module>` links per the techwiki template):
from parrot.human.models import HitlCommentRequired, comment_requirement, COMMENT_MAX_LENGTH   # models.py:737/756/135
from parrot.human.events import ResponseComment, HitlTierEvent                                # events.py:161
from parrot.human.manager import HumanInteractionManager    # attach_comment added by TASK-6459
from parrot.human.approval import HumanApprovalTool         # comment_mode/comment_enforcement/notify_comment (TASK-6268)
```

### Existing Signatures to Use
```text
wiki/integrations/hitl-teams-channel.md — sections: Purpose(13) Public API(35) … Cancel / Update(361) … Gotchas(506) Related(530)
wiki/integrations/hitl-audit.md        — sections: … Event Catalogue and Ordering(405) Gotchas(523) Related(647)
wiki/integrations/hitl-audit.md:425    — | `hitl.response.commented` | a comment attached to an already-recorded decision (FEAT-996 amendment); `details.comment`, `causation_id` = the decision receipt | |
sdd/templates/techwiki-page.md         — frontmatter title/summary; sections Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas, Related
```

### Does NOT Exist
- ~~`wiki/integrations/hitl-decision-comments.md`~~ — this task creates it.
- ~~a web UI for `hitl:question` in this repo~~ — external; document only the payload/response contract.
- ~~comments on MULTI_CHOICE / POLL / FORM, edit history, late comments delivered to a resumed LLM~~ —
  Deferred in the spec; list them under "Gotchas"/"Not supported", never as features.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/integrations/hitl-decision-comments.md", "action": "CREATE"},
    {"path": "wiki/integrations/hitl-teams-channel.md", "action": "MODIFY"},
    {"path": "wiki/integrations/hitl-audit.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Read the merged code of TASK-6459/6460/6461 first and document what it **does**, not the spec's intent —
  where they differ, the code wins and the difference goes into the Completion Note.
- Public API links use `ref:<defining_module>` (`ref:parrot.human.models`, `ref:parrot.human.events`,
  `ref:parrot.human.manager`), class/function names only in the label.
- Repository files outside `wiki/` are linked with a commit-pinned GitHub URL.
- Examples must be copy-pasteable (`HumanApprovalTool(..., comment_mode="required_on_reject")`, an
  `on_event` callback reading `event.comment`).

---

## Implementation Blueprint

### Steps (in order)
1. Create the new page from the techwiki template — *why*: AC27 requires it to exist.
2. Append "Decision comments" to `hitl-teams-channel.md` before `## Gotchas`, link the new page in `## Related`.
3. Extend `hitl-audit.md` (detail keys near the response-event description; amendment note beside the
   existing catalogue row — keep the row's first two columns unchanged).
4. Run the checker.

### `wiki/integrations/hitl-decision-comments.md` (CREATE)
```markdown
---
title: "HITL decision comments (FEAT-996)"
summary: "Ask approvers for a reason with their decision; enforce it, journal it and deliver it to agents, callbacks and cards."
---

# HITL decision comments (FEAT-996)

## Purpose
<!-- FILL IN: problem (#2320), what a comment is (typed field next to the decision, never inside it) -->

## Public API
- [`comment_requirement`](ref:parrot.human.models) — the requirement of one decision
- [`HitlCommentRequired`](ref:parrot.human.models) — strict refusal
- [`ResponseComment`](ref:parrot.human.events) — one vote's comment in `HitlTierEvent.comments`
- [`HumanInteractionManager.attach_comment`](ref:parrot.human.manager) — late comment (amendment)

## Configuration & Parameters
<!-- FILL IN: table of HumanInteraction / ChoiceOption fields, HumanApprovalTool ctor args, HumanTool LLM args -->

## Usage Examples
<!-- FILL IN: approval tool with required_on_reject; on_event reading comment/comments -->

## Channels
<!-- FILL IN: Teams, Web (payload keys, body.comment, 422 comment_required), Telegram (soft/strict), CLI -->

## Migration from the `billing_reason` wrapper
<!-- FILL IN: delete the renderer/on_turn wrappers; set comment_mode; read HitlTierEvent.comment / journal details.comment -->

## Gotchas
<!-- FILL IN: Telegram in-memory state, old Teams clients, escalate ignores comments, get_result() omits amendments, 500/1000 limits -->

## Related
- [Teams HITL channel](hitl-teams-channel.md) — card rendering
- [HITL audit](hitl-audit.md) — evidence keys and topics
```

### FILL IN checklist
- [ ] every section of the new page filled from the merged code
- [ ] Teams section + Related link
- [ ] audit detail keys + amendment note (catalogue row kept intact)
- [ ] `parrot sdd techwiki check` passes

---

## Acceptance Criteria

- [ ] AC27 the three §10 pages exist/updated; `parrot sdd techwiki check --spec sdd/specs/reject-reason-adaptive-card.spec.md --root .` passes.
- [ ] `test_hitl_audit_documentation_contract` still passes (catalogue table intact).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_bootstrap.py -q`

Also run (not a test runner, so not listed above): `parrot sdd techwiki check --spec sdd/specs/reject-reason-adaptive-card.spec.md --root .`

---

## Test Specification

No new tests: documentation task. The topic-catalogue contract test in `test_hitl_bootstrap.py` guards
`hitl-audit.md`; the techwiki checker guards the page set.

---

## Agent Instructions

Standard (see `sdd/templates/task.md`).

---

## Completion Note


- Task: TASK-6462
- Feature: reject-reason-adaptive-card
- Implementation SHA: aa8a1ed0121065ea5139c4628420723bf72a87c9
- Closed at (UTC): 2026-12-15T00:55:48+00:00
- Fix commits: aa8a1ed0121065ea5139c4628420723bf72a87c9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:c85320889413968a4f8db3ee (doc-section-inserted-inside-table, fixed in aa8a1ed012). Known pre-existing failure: test_hitl_audit_documentation_contract (module-level (ref:) format) fails at base too. |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 214s · Tokens: 2476590 in / 6068 out |
