# TASK-6257: Documentation — wiki/integrations/hitl-teams-channel.md

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6252, TASK-6253, TASK-6254, TASK-6255, TASK-6256
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 6 for FEAT-993. Operators need to understand when buttons disappear, how to preserve Spanish labels, and the difference between cosmetic best-effort updates and authoritative server decisions.

---

## Scope

**Ladder**: R6 · reuses `wiki/integrations/hitl-teams-channel.md` (existing page) · serves AC 11 · new code sections updated · est. docs (no production LOC)

Update Redis, Interaction Types/escalation example, Cancel / Update, Sent Activity Map and late-reply troubleshooting. Align outdated claims about discarded attributable late replies with actual manager audit behavior. Use ref: links to defining modules as in sdd/templates/techwiki-page.md; repository links outside wiki must be commit-pinned. Keep examples credential-free by using environment-backed config. Record real-tenant reply_to_id/display-name checks as outstanding, not as verified by unit tests.

### Binding module requirements (spec §3)

- **Path**: `wiki/integrations/hitl-teams-channel.md`
- **Responsibility**: describe the card states, the per-delivery Redis key, the `texts` setting, and the
  channel hook.
- **Depends on**: Module 5.
- **Interface Skeleton**: none (documentation).

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Documents PromptState/update_interaction from TASK-6252, manager verdict/lifecycle semantics from TASK-6253, SentActivityStore keys from TASK-6254, renderer texts/states from TASK-6255, and TeamsHitlConfig/on_turn wiring from TASK-6256; runs after all documented owners.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | Module 6 deliverable |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from parrot.human.channels.teams import TeamsHitlConfig
# PromptState and the update/text APIs are supplied by the declared dependencies.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/human/channels/base.py:47
class HumanChannel(ABC):
```

```python
# packages/ai-parrot/src/parrot/human/manager.py:1686
async def receive_response(self, response: HumanResponse) -> None:
```

```python
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:162
class SentActivityStore():
```

```python
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:83
class TeamsCardRenderer():
```

```python
# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:736
class TeamsHitlConfig(BaseModel):
```

### Does NOT Exist

- Per-recipient locales, durable/retried card updates and texts environment variables are not implemented.
- Prompt updates do not invalidate submissions; server terminal claims remain authoritative.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/integrations/hitl-teams-channel.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/channels/base.py#HumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHitlConfig"
  ]
}
```

---

## Implementation Notes

Keep changes limited to declared files. Use typed functions and Google-style docstrings; preserve existing import conventions. Use the shared activated venv and prefix worktree tests with PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src. Do not uv sync in a worktree. Store validation output under artifacts/logs/FEAT-993/. No source implementation is part of this planning run.

No Delegation Contract is signed: the blueprints retain bounded test/behavior or documentation decisions and therefore use the normal implementation route.

---

## Implementation Blueprint

These are scoped edit fragments, not replacement files unless marked CREATE. Complete every FILL IN before finalizing implementation.

### Steps (in order)

1. Recheck the listed anchors and dependency contracts — source freshness protects against unrelated changes.
2. Apply the mechanical signatures, imports and wiring below — the spec fixes their public contract.
3. Complete the bounded behaviors and test cases from Scope — tests must exercise the stated outcomes.
4. Run this task's Validation Commands and changed-file lint — verify the contract without widening scope.

### `wiki/integrations/hitl-teams-channel.md` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``- `hitl:teams:sent:{interaction_id}` — sent-activity map (for cancel/update).``; occurrences: 1; `wiki/integrations/hitl-teams-channel.md:72`.

```markdown
<!-- Anchor: '- `hitl:teams:sent:{interaction_id}` — sent-activity map (for cancel/update).'; occurrences: 1; verified: wiki/integrations/hitl-teams-channel.md:72 -->
## Purpose
<!-- Preserve the setup guide; explain HITL prompt updates in private Teams chats. -->

## Public API
- [HumanChannel.update_interaction](ref:parrot.human.channels.base)
- [HumanInteractionManager.receive_response](ref:parrot.human.manager)
- [TeamsCardRenderer.render_resolved](ref:parrot.integrations.msteams.hitl_cards)
- [SentActivityStore](ref:parrot.integrations.msteams.proactive)

## Configuration & Parameters
<!-- FILL IN: actual texts keys/defaults and a complete Spanish override example;
     credentials remain in environment variables; texts is configured in code. -->

## Usage Examples
<!-- FILL IN: complete TeamsHitlConfig(texts=...) example against the landed API. -->

## Gotchas
<!-- FILL IN: seven states, RECORDED/ESCALATED retention, terminal deletion,
     best-effort/no retry, cached convref requirement, late-click rejection. -->

## Related
<!-- FILL IN: commit-pinned spec link and existing related wiki pages. -->
```

**Why**: Operators need to understand when buttons disappear, how to preserve Spanish labels, and the difference between cosmetic best-effort updates and authoritative server decisions. Read sdd/templates/techwiki-page.md, preserve setup details, and replace stale text in the named existing sections.

### FILL IN checklist

- [ ] `wiki/integrations/hitl-teams-channel.md` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] Exactly the declared wiki page is updated using techwiki-page.md sections while preserving setup information.
- [ ] All seven states, partial/escalated retention, final deletion and best-effort behavior are documented.
- [ ] Both Redis key forms, stored question, seven-day TTL and legacy fallback are described accurately.
- [ ] English defaults, override keys and a working Spanish configuration example are present.
- [ ] The optional channel hook, callback verdicts, ignored-response reply and API reference links match landed behavior.
- [ ] parrot sdd techwiki check passes for this spec.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/hitl-update-adaptive-cards.spec.md --root .`

---

## Test Specification

Validate the single updated page against the spec's docs contract. Verify reference targets and examples against the dependency implementations; real-tenant behavior remains a manual follow-up.

---

## Agent Instructions

1. Use `$sdd-start TASK-6257` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6257
- Feature: hitl-update-adaptive-cards
- Implementation SHA: 1e0f8a5d5062e65e7c646d25042ccbbf56fda518
- Closed at (UTC): 2026-12-08T20:05:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 346.6s · Tokens: n/a |
